async function req(method, path, body) {
  const res = await fetch(path, {
    method,
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof data.detail === "string" ? data.detail : `Request failed (${res.status})`;
    throw new Error(detail);
  }
  return data;
}

export const api = {
  health: () => req("GET", "/api/health"),
  demo: () => req("GET", "/api/demo"),
  decisions: () => req("GET", "/api/decisions?limit=300"),
  memories: () => req("GET", "/api/memories"),
  memory: (id) => req("GET", `/api/memories/${id}`),
  graph: () => req("GET", "/api/graph"),
  review: () => req("GET", "/api/review"),
  sources: () => req("GET", "/api/sources"),
  step: () => req("POST", "/api/demo/step"),
  runAll: () => req("POST", "/api/demo/run?include_llm_steps=true"),
  reset: () => req("POST", "/api/demo/reset"),
  ingestText: (body) => req("POST", "/api/ingest/text", body),
  query: (body) => req("POST", "/api/query", body),
  resolve: (id, action) => req("POST", `/api/review/${id}`, { action }),
  benchmark: () => req("GET", "/api/benchmark"),
  runBenchmark: () => req("POST", "/api/benchmark/run"),
};
