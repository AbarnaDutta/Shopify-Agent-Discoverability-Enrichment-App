// app/routes/webhooks.products.update.jsx 
import { authenticate } from "../shopify.server";

const BACKEND_URL = "https://geo.properoapps.in/api";

export const action = async ({ request }) => {
  const { shop, payload } = await authenticate.webhook(request);

  const productId = payload?.admin_graphql_api_id || payload?.id;

  if (shop && productId) {
    try {
      await fetch(`${BACKEND_URL}/webhooks/product-updated`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "x-internal-secret": process.env.INTERNAL_API_SECRET || "",
        },
        body: JSON.stringify({ shop_domain: shop, product_id: String(productId) }),
        signal: AbortSignal.timeout(5000),
      });
    } catch (error) {
      console.error("Product update forward failed:", error);
    }
  }

  return new Response(null, { status: 200 });
};