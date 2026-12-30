// app/routes/webhooks.products.update.jsx
import { authenticate } from "../shopify.server";
import { backendFetch } from "../utils/backend.server";

export const action = async ({ request }) => {
  const { shop, payload } = await authenticate.webhook(request);
  const productId = payload?.admin_graphql_api_id || payload?.id;

  if (shop && productId) {
    try {
      const res = await backendFetch("/webhooks/product-updated", {
        method: "POST",
        body: JSON.stringify({ shop_domain: shop, product_id: String(productId) }),
        signal: AbortSignal.timeout(4000),
      });
      if (res.status >= 500) return new Response(null, { status: 500 });
    } catch (error) {
      console.error("Product update forward failed:", error);
      return new Response(null, { status: 500 });
    }
  }

  return new Response(null, { status: 200 });
};