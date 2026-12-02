const DEFAULT_BACKEND = "https://rag-backend-production-b8295f0f.up.railway.app";

export default async function handler(req, res) {
  if (req.method === "GET") {
    const backend = (process.env.BACKEND_URL || DEFAULT_BACKEND).replace(/\/+$/, "");
    try {
      const r = await fetch(`${backend}/health`);
      const text = await r.text();
      res.status(r.status).setHeader("Content-Type", "application/json").send(text);
    } catch (err) {
      res.status(502).json({ ok: false, error: String(err) });
    }
    return;
  }

  if (req.method !== "POST") {
    res.status(405).json({ error: "method not allowed" });
    return;
  }

  const backend = (process.env.BACKEND_URL || DEFAULT_BACKEND).replace(/\/+$/, "");
  const headers = { "Content-Type": "application/json" };
  const apiKey = (process.env.BACKEND_API_KEY || "").trim();
  if (apiKey) headers["Authorization"] = `Bearer ${apiKey}`;

  try {
    const body = typeof req.body === "string" ? req.body : JSON.stringify(req.body || {});
    const upstream = await fetch(`${backend}/ask`, {
      method: "POST",
      headers,
      body,
    });
    const text = await upstream.text();
    res.status(upstream.status).setHeader("Content-Type", "application/json; charset=utf-8").send(text);
  } catch (err) {
    res.status(502).json({
      answer: "Koneksi ke backend resep sedang terganggu. Silakan coba lagi.",
      sources: [],
      route: "error",
      error: String(err),
    });
  }
}
