// app/utils/billing.server.js
import { fetchActiveSubscription } from "../partner-api.server";
import { planKeyFromSubscription } from "./plans.server";
import { backendFetch } from "./backend.server";

const CACHE_TTL_MS = 5 * 60 * 1000;
const cache = new Map(); // shop -> { until, value }

export function clearPlanCache(shop) {
  if (shop) cache.delete(shop);
}

export function planSelectionUrl(shop) {
  const storeHandle = shop.replace(/\.myshopify\.com$/i, "");
  return `https://admin.shopify.com/store/${storeHandle}/charges/${process.env.SHOPIFY_APP_HANDLE}/pricing_plans`;
}

// Returns { planKey, subscription } or null when the shop has no subscription.
export async function getShopPlan({ admin, session }) {
  const shop = session.shop;
  const hit = cache.get(shop);
  if (hit && hit.until > Date.now()) return hit.value;

  const response = await admin.graphql(`{ shop { id } }`);
  const {
    data: {
      shop: { id: shopId },
    },
  } = await response.json();

  let subscription;
  try {
    subscription = await fetchActiveSubscription(shopId);
  } catch (error) {
    if (hit) return hit.value;
    throw error;
  }
  if (!subscription) {
    await syncPlanToBackend(shop, "free"); // cancelled plans drop back to free
    return null;
  }

  const value = { planKey: planKeyFromSubscription(subscription), subscription };
  // Cache only after the backend has the plan, so a failed sync is retried.
  const synced = await syncPlanToBackend(shop, value.planKey);

  if (!synced) {
    throw new Error(
      `Unable to synchronize the Shopify subscription for ${shop}`
    );
  }

  cache.set(shop, {
    until: Date.now() + CACHE_TTL_MS,
    value,
  });

  return value;
}

// Use in the app.jsx loader. Merchants with no plan chosen go to Shopify's plan page.
export async function requirePlan({ admin, session, redirect }) {
  const result = await getShopPlan({ admin, session });
  if (!result) {
    throw redirect(planSelectionUrl(session.shop), { target: "_top" });
  }
  return result;
}

export async function syncPlanToBackend(shopDomain, planKey) {
  try {
    const res = await backendFetch("/plan", {
      method: "PUT",
      body: JSON.stringify({ shop_domain: shopDomain, plan: planKey }),
    });
    if (!res.ok) console.error(`[billing] Backend plan sync failed: ${res.status}`);
    return res.ok;
  } catch (error) {
    console.error("[billing] Backend plan sync error:", error);
    return false;
  }
}