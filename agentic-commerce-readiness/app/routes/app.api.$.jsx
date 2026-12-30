import { authenticate } from "../shopify.server";
import { backendFetch } from "../utils/backend.server";

const ALLOWED = [
  /^audits\/latest$/, /^audits\/history$/, /^products$/, /^products\/detail$/,
  /^agent-discovery\/check$/, /^report-requests\/[0-9a-f-]{36}$/,
];

export const loader = async ({ request, params }) => {
  const { session } = await authenticate.admin(request);
  const path = params["*"] || "";
  if (!ALLOWED.some((r) => r.test(path))) {
    return Response.json({ detail: "Not found" }, { status: 404 });
  }
  const query = new URL(request.url).searchParams;
  query.set("shop_domain", session.shop); 
  try {
    const res = await backendFetch(`/${path}?${query}`, { signal: AbortSignal.timeout(30000) });
    return new Response(await res.text(), {
      status: res.status,
      headers: { "Content-Type": "application/json" },
    });
  } catch {
    return Response.json({ detail: "Could not reach the backend." }, { status: 502 });
  }
};