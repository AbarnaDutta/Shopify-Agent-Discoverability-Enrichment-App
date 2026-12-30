// Display copy and limits for the UI. Plan handles must match the handles you
// create in the Partner Dashboard. The BACKEND must enforce the real limits.
// app/utils/plans.server.js
export const FREE = "free";

export const PLANS = {
  free: {
    key: "free",
    name: "Free",
    price: 0,
    products: 10,
    analysesPerMonth: 30,
    dailyCap: 10,
    autoAudit: "Monthly",
    bulkFixes: true,
  },
  starter: {
    key: "starter",
    name: "Starter",
    price: 19,
    products: 100,
    analysesPerMonth: 300,
    dailyCap: 100,
    autoAudit: "Monthly",
    bulkFixes: true,
  },
  growth: {
    key: "growth",
    name: "Growth",
    price: 49,
    products: 500,
    analysesPerMonth: 1500,
    dailyCap: 500,
    autoAudit: "Weekly",
    bulkFixes: true,
  },
  pro: {
    key: "pro",
    name: "Pro",
    price: 149,
    products: 2500,
    analysesPerMonth: 5000,
    dailyCap: 1000,
    autoAudit: "Daily",
    bulkFixes: true,
  },
};

export const PLAN_ORDER = ["free", "starter", "growth", "pro"];

// Subscription -> plan key. An unknown handle falls back to Free (fail closed).
export function planKeyFromSubscription(subscription) {
  const handle = subscription?.items?.find((i) => PLANS[i.handle])?.handle;

  if (!handle || !PLANS[handle]) {
    throw new Error(
      `Unknown or missing Shopify plan handle: ${handle ?? "none"}`
    );
  }

  return handle;
}