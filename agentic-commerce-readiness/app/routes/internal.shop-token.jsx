// agentic-commerce-readiness/app/routes/internal.shop-token.jsx
import crypto from "node:crypto";
import { unauthenticated } from "../shopify.server";
import { getShopPlan } from "../utils/billing.server";

export const action = async ({ request }) => {
  const got = Buffer.from(request.headers.get("x-internal-secret") || "");
  const want = Buffer.from(process.env.INTERNAL_API_SECRET || "");
  if (!want.length || got.length !== want.length || !crypto.timingSafeEqual(got, want)) {
    return new Response(null, { status: 401 });
  }
  const { shop } = await request.json();
  const { admin, session } = await unauthenticated.admin(shop);
  if (!(await getShopPlan({ admin, session }))) return new Response(null, { status: 403 });
  return Response.json({ access_token: session.accessToken });
};