import { authenticate } from "../shopify.server";
import db from "../db.server";

const BACKEND_URL = "https://geo.properoapps.in/api";

export const action = async ({ request }) => {
  const { shop, session, topic } = await authenticate.webhook(request);

  console.log(`Received ${topic} webhook for ${shop}`);

  // Webhook requests can trigger multiple times and after an app has already been uninstalled.
  // If this webhook already ran, the session may have been deleted previously.
  if (session) {
    await db.session.deleteMany({ where: { shop } });
  }

  // Always forward (idempotent): clears the stored token and switches off automation.
  try {
    await fetch(`${BACKEND_URL}/webhooks/app-uninstalled`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "x-internal-secret": process.env.INTERNAL_API_SECRET || "",
      },
      body: JSON.stringify({ shop_domain: shop }),
      signal: AbortSignal.timeout(5000),
    });
  } catch (error) {
    console.error("Uninstall forward failed:", error);
  }

  return new Response();
};