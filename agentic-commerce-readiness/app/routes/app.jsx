// agentic-commerce-readiness/app/routes/app.jsx
import { Outlet, useLoaderData, useRouteError } from "react-router";
import { boundary } from "@shopify/shopify-app-react-router/server";
import { AppProvider } from "@shopify/shopify-app-react-router/react";
import { authenticate } from "../shopify.server";
import { requirePlan } from "../utils/billing.server";

export async function loader({ request }) {
  const { admin, session, redirect } = await authenticate.admin(request);

  // Merchants with no plan go to Shopify's plan page (redirect is thrown).
  // If the plan lookup itself fails, let the merchant in; the backend enforces limits.
  let planKey = null;
  try {
    ({ planKey } = await requirePlan({ admin, session, redirect }));
  } catch (error) {
    if (error instanceof Response) throw error;
    console.error("[billing] Plan check failed, continuing:", error);
  }

  return {
    apiKey: process.env.SHOPIFY_API_KEY || "",
    shopDomain: session?.shop || null,
    planKey,
  };
}

export default function App() {
  const { apiKey } = useLoaderData();

  return (
    <AppProvider embedded apiKey={apiKey}>
      <s-app-nav>
        <s-link href="/app">Dashboard</s-link>
        <s-link href="/app/issues">Issues</s-link>
        <s-link href="/app/products">Products</s-link>
        <s-link href="/app/agent-discovery">Agent Discovery</s-link>
        <s-link href="/app/monitoring">Monitoring</s-link>
        <s-link href="/app/plan">Plan</s-link>
        <s-link href="/app/settings">Settings</s-link>
      </s-app-nav>
      <Outlet />
    </AppProvider>
  );
}

// Shopify needs React Router to catch some thrown responses, so that their headers are included in the response.
export function ErrorBoundary() {
  return boundary.error(useRouteError());
}

export const headers = (headersArgs) => {
  return boundary.headers(headersArgs);
};