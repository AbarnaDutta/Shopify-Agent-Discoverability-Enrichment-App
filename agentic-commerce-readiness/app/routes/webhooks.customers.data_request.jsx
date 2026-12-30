// app/routes/webhooks.customers.data_request.jsx
import { authenticate } from "../shopify.server";

// The app stores no customer data, so there is nothing to return or delete.
export const action = async ({ request }) => {
  const { shop, topic } = await authenticate.webhook(request); // 401 if HMAC is bad
  console.log(`[webhook] ${topic} for ${shop}`);
  return new Response();
};