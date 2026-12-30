//app/welcome.jsx
import { authenticate } from "../shopify.server";
import { clearPlanCache, requirePlan } from "../utils/billing.server";

export const loader = async ({ request }) => {
  const { admin, session, redirect } = await authenticate.admin(request);
  clearPlanCache(session.shop);
  await requirePlan({ admin, session, redirect });
  return redirect("/app");
};