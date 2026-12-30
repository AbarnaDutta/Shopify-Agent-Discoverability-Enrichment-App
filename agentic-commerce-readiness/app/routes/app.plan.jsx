import { Form, useLoaderData } from "react-router";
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
    plans: PLANS,
    planOrder: PLAN_ORDER,
    pendingKey: sub?.pendingUpdate?.items?.find((i) => PLANS[i.handle])?.handle ?? null,
    cancelAtEndOfCycle: Boolean(sub?.cancelAtEndOfCycle),
    cycleEnd: sub?.currentBillingCycle?.endTime ?? null,
    trialEndsAt: sub?.trialEndsAt ?? null,
  };
};

// Plan changes happen on Shopify's hosted plan page, outside the app frame.
export const action = async ({ request }) => {
  const { session, redirect } = await authenticate.admin(request);
  return redirect(planSelectionUrl(session.shop), { target: "_top" });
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
  const { loadError, currentKey, plans, planOrder, pendingKey, cancelAtEndOfCycle, cycleEnd, trialEndsAt } =
    useLoaderData();

  const current = currentKey ? plans[currentKey] : null;
  const pending = pendingKey ? plans[pendingKey] : null;

  return (
    <main className="min-h-screen bg-[var(--app-bg)] px-5 py-8 sm:px-8">
      <div className="mx-auto max-w-5xl">
        <h1 className="mb-1 text-2xl font-bold text-[var(--app-text)]">Plan</h1>
        <p className="mb-6 text-sm text-[var(--app-muted)]">
          Your current plan and what each plan includes.
        </p>

        {loadError && (
          <div
            role="alert"
            className="mb-6 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800"
          >
            Could not load your current plan. Please refresh the page.
          </div>
        )}

        <section className="mb-6 rounded-xl border border-[var(--app-border)] bg-white p-5 shadow-sm">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <p className="text-xs font-bold uppercase tracking-wide text-[var(--app-muted)]">
                Current plan
              </p>
              <p className="text-xl font-bold text-[var(--app-text)]">
                {current ? current.name : "No plan selected"}
              </p>
              {current && (
                <p className="text-sm text-[var(--app-muted)]">
                  {current.price === 0 ? "Free" : `$${current.price} a month`}
                </p>
              )}
              {trialEndsAt && (
                <p className="mt-1 text-sm text-[var(--app-muted)]">
                  Trial ends {fmtDate(trialEndsAt)}.
                </p>
              )}
              {pending && (
                <p className="mt-1 text-sm text-amber-700">
                  Changes to {pending.name} on {fmtDate(cycleEnd) || "your next billing date"}.
                </p>
              )}
              {cancelAtEndOfCycle && (
                <p className="mt-1 text-sm text-amber-700">
                  Cancels on {fmtDate(cycleEnd) || "your next billing date"}.
                </p>
              )}
            </div>
            <Form method="post">
              <button
                type="submit"
                className="rounded-md bg-[var(--app-green)] px-5 py-3 text-sm font-semibold text-white"
              >
                {current ? "Change plan" : "Choose a plan"}
              </button>
            </Form>
          </div>
        </section>

        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {planOrder.map((key) => { 
            const plan = plans[key];
            const isCurrent = key === currentKey;
            return (
              <div
                key={key}
                className={`rounded-xl border bg-white p-5 shadow-sm ${
                  isCurrent ? "border-[var(--app-green)]" : "border-[var(--app-border)]"
                }`}
              >
                <h2 className="text-base font-bold text-[var(--app-text)]">{plan.name}</h2>
                <p className="mb-3 text-sm text-[var(--app-muted)]">
                  {plan.price === 0 ? "$0" : `$${plan.price} a month`}
                </p>
                <ul className="space-y-1 text-sm text-[var(--app-text)]">
                  <li>{plan.products.toLocaleString()} products</li>
                  <li>{plan.analysesPerMonth.toLocaleString()} AI analyses a month</li>
                  <li>{plan.dailyCap.toLocaleString()} a day</li>
                  <li>{plan.autoAudit} auto-audit</li>
                </ul>
                {isCurrent && (
                  <p className="mt-3 text-xs font-semibold text-green-700">Current plan</p>
                )}
              </div>
            );
          })}
        </div>

        <p className="mt-4 text-xs text-[var(--app-muted)]">
          Stores above 2,500 products: $30 a month for each extra 1,000 products.
        </p>
      </div>
    </main>
  );
}