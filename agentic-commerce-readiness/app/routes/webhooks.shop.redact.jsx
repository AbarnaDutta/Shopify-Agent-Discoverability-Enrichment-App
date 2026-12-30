// app/routes/webhooks.shop.redact.jsx
import { authenticate } from "../shopify.server";
import db from "../db.server";
import { backendFetch } from "../utils/backend.server";

export const action = async ({ request }) => {
  const { shop } = await authenticate.webhook(request); // 401 if HMAC is bad

  await db.session.deleteMany({ where: { shop } });

  const res = await backendFetch("/webhooks/shop-redact", {
    method: "POST",
    body: JSON.stringify({ shop_domain: shop }),
    signal: AbortSignal.timeout(4000),
  });
  // A 500 makes Shopify send the webhook again.
  return new Response(null, { status: res.ok ? 200 : 500 });
};