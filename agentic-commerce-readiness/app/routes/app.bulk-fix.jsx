// app/routes/app.bulk-fix.jsx
import { authenticate } from "../shopify.server";
import { backendFetch } from "../utils/backend.server";

const API_BASE = "https://geo.properoapps.in/api";

async function backendJson(path, init) {
  try {
    const res = await backendFetch(path, { signal: AbortSignal.timeout(60000), ...init });
    const data = await res.json().catch(() => ({ detail: "Invalid response from fix backend." }));
    return Response.json(data, { status: res.status });
  } catch {
    return Response.json({ detail: "Could not reach the fix backend." }, { status: 502 });
  }
}

async function backendCsv(path, fallbackName) {
  try {
    const res = await backendFetch(path, { signal: AbortSignal.timeout(60000) });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      return Response.json(
        { detail: typeof data.detail === "string" ? data.detail : "Could not build the file." },
        { status: res.status }
      );
    }
    const disposition = res.headers.get("content-disposition") || "";
    const match = disposition.match(/filename="([^"]+)"/);
    return Response.json({ csv: await res.text(), filename: match?.[1] || fallbackName });
  } catch {
    return Response.json({ detail: "Could not reach the fix backend." }, { status: 502 });
  }
}

export async function loader({ request }) {
  const { session } = await authenticate.admin(request);
  const url = new URL(request.url);
  const intent = url.searchParams.get("intent");
  const shop = encodeURIComponent(session.shop);
  const jobId = encodeURIComponent(url.searchParams.get("job_id") || "");

  if (intent === "active") return backendJson(`/bulk-fix/jobs/active?shop_domain=${shop}`);
  if (intent === "job") return backendJson(`/bulk-fix/jobs/${jobId}?shop_domain=${shop}`);
  if (intent === "template") {
    return backendCsv(`/bulk-fix/template?shop_domain=${shop}`, "bulk-fix-template.csv");
  }
  if (intent === "report") {
    return backendCsv(`/bulk-fix/jobs/${jobId}/report?shop_domain=${shop}`, "bulk-fix-report.csv");
  }
  return Response.json({ detail: "Unknown request." }, { status: 400 });
}

export async function action({ request }) {
  const { session } = await authenticate.admin(request);
  if (!session?.shop || !session?.accessToken) {
    return Response.json({ detail: "Shopify session is not authenticated." }, { status: 401 });
  }

  const payload = await request.json();
  const post = (path, body) =>
    backendJson(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

  if (payload.intent === "preview") {
    return post("/bulk-fix/preview", { shop_domain: session.shop, csv_text: payload.csv_text });
  }
  if (payload.intent === "start") {
    return post("/bulk-fix/jobs", {
      shop_domain: session.shop,
      access_token: session.accessToken,
      csv_text: payload.csv_text,
      filename: payload.filename,
      merchant_approved: payload.merchant_approved === true,
    });
  }
  if (payload.intent === "cancel") {
    return post(
      `/bulk-fix/jobs/${encodeURIComponent(payload.job_id)}/cancel?shop_domain=${encodeURIComponent(session.shop)}`,
      {}
    );
  }
  return Response.json({ detail: "Unknown request." }, { status: 400 });
}