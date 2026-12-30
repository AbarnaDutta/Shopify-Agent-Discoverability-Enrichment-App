import { authenticate } from "../shopify.server";
import db from "../db.server";
import { backendFetch } from "../utils/backend.server";
import { clearPlanCache } from "../utils/billing.server";

export const action = async ({ request }) => {
  const { shop } = await authenticate.webhook(request);
  clearPlanCache(shop);
  await db.session.deleteMany({ where: { shop } });

  const res = await backendFetch("/webhooks/app-uninstalled", {
    method: "POST",
    body: JSON.stringify({ shop_domain: shop }),
    signal: AbortSignal.timeout(4000),
  });
  return new Response(null, { status: res.ok ? 200 : 500 });
};