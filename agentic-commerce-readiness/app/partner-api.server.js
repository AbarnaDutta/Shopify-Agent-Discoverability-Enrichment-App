// Shopify App Pricing: subscription status comes from the Partner API,
// not from the Admin API or billing.check().
// app/partner-api.server.js
const PARTNER_API_VERSION = process.env.SHOPIFY_PARTNER_API_VERSION || "2026-07";

const ACTIVE_SUBSCRIPTION_QUERY = `
  query ActiveSubscription($appId: ID!, $shopId: ID!) {
    activeSubscription(appId: $appId, shopId: $shopId) {
      billingPeriod
      cancelAtEndOfCycle
      trialEndsAt
      currentBillingCycle { endTime }
      items { handle }
      pendingUpdate {
        billingPeriod
        items { handle }
      }
    }
  }
`;

export async function fetchActiveSubscription(shopId) {
  for (let attempt = 0; attempt < 3; attempt++) {
    const res = await fetch(
      `https://partners.shopify.com/${process.env.SHOPIFY_PARTNER_ORG_ID}/api/${PARTNER_API_VERSION}/graphql.json`,
      {
        method: "POST",
        signal: AbortSignal.timeout(5000),
        headers: {
          "Content-Type": "application/json",
          "X-Shopify-Access-Token": process.env.SHOPIFY_PARTNER_API_ACCESS_TOKEN,
        },
        body: JSON.stringify({
          query: ACTIVE_SUBSCRIPTION_QUERY,
          variables: { appId: process.env.SHOPIFY_APP_GID, shopId },
        }),
      }
    );
    if (res.status === 429) {
      await new Promise((r) => setTimeout(r, 1000 * (attempt + 1)));
      continue;
    }
    if (!res.ok) throw new Error(`Partner API ${res.status}`);
    const { data, errors } = await res.json();
    if (errors || !data) throw new Error(`Partner API: ${JSON.stringify(errors)}`);
    return data.activeSubscription;
  }
  throw new Error("Partner API rate limited");
}