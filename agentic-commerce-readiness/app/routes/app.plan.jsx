import { useLoaderData } from "react-router";
import { authenticate } from "../shopify.server";
import { getShopPlan, planSelectionUrl } from "../utils/billing.server";
import { PLANS, PLAN_ORDER } from "../utils/plans.server";

export const loader = async ({ request }) => {
  const { admin, session } = await authenticate.admin(request);

  let result = null;
  let loadError = false;
  try {
    result = await getShopPlan({ admin, session });
  } catch (error) {
    console.error("[plan] Could not load plan:", error);
    loadError = true;
  }
  const sub = result?.subscription;

  return {
    loadError,
    currentKey: result?.planKey ?? null,
    planUrl: planSelectionUrl(session.shop),
    plans: PLANS,
    planOrder: PLAN_ORDER,
    pendingKey: sub?.pendingUpdate?.items?.find((i) => PLANS[i.handle])?.handle ?? null,
    cancelAtEndOfCycle: Boolean(sub?.cancelAtEndOfCycle),
    cycleEnd: sub?.currentBillingCycle?.endTime ?? null,
    trialEndsAt: sub?.trialEndsAt ?? null,
  };
};

const fmtDate = (value) =>
  value
    ? new Date(value).toLocaleDateString(undefined, {
        year: "numeric",
        month: "short",
        day: "numeric",
      })
    : null;

export default function PlanPage() {
  const {
    loadError, currentKey, planUrl, plans, planOrder,