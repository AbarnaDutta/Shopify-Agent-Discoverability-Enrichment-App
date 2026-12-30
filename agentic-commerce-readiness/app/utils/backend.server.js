// app/utils/backend.server.js
// Every call from the Shopify app to the Python backend goes through here.
export function backendFetch(path, options = {}) {
  const { headers, ...rest } = options;
  return fetch(`${process.env.BACKEND_URL}${path}`, {
    signal: AbortSignal.timeout(15000),
    ...rest,
    headers: {
      "Content-Type": "application/json",
      ...headers,
      "x-internal-secret": process.env.INTERNAL_API_SECRET || "",
    },
  });
}