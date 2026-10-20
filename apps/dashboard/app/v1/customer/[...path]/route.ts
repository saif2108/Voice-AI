/** Fixed upstream namespace; forwards customer cookies, never staff authorization. */
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

async function proxy(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const { path } = await context.params;
  if (path.some((part) => !/^[a-zA-Z0-9_-]+$/.test(part))) return new Response(null, { status: 404 });
  const backend = process.env.CUSTOMER_API_BASE_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000";
  const endpoint = new URL(`/v1/customer/${path.map(encodeURIComponent).join("/")}`, backend);
  endpoint.search = new URL(request.url).search;
  const headers = new Headers();
  for (const name of ["cookie", "content-type", "origin", "x-csrf-token", "x-claim-context", "idempotency-key", "last-event-id"]) {
    const value = request.headers.get(name); if (value) headers.set(name, value);
  }
  try {
    // Preserve binary evidence bytes. Bound chunked bodies as well as declared lengths.
    let body: Uint8Array | undefined;
    if (!["GET", "HEAD"].includes(request.method)) {
      const reader = request.body?.getReader();
      const chunks: Uint8Array[] = []; let size = 0;
      if (reader) {
        try {
          while (true) {
            const item = await reader.read(); if (item.done) break;
            size += item.value.length;
            if (size > 5 * 1024 * 1024) { await reader.cancel(); return Response.json({ code: "evidence_size_invalid", message: "Request exceeds 5 MiB" }, { status: 413 }); }
            chunks.push(item.value);
          }
        } finally { reader.releaseLock(); }
      }
      body = new Uint8Array(size); let offset = 0;
      for (const chunk of chunks) { body.set(chunk, offset); offset += chunk.length; }
    }
    const upstream = await fetch(endpoint, { method: request.method, headers, body: body as BodyInit | undefined, cache: "no-store", redirect: "manual", signal: request.signal });
    const responseHeaders = new Headers(upstream.headers);
    responseHeaders.delete("content-encoding"); responseHeaders.delete("content-length");
    responseHeaders.set("Cache-Control", "no-store"); responseHeaders.set("Referrer-Policy", "no-referrer");
    if (upstream.body && upstream.headers.get("content-type")?.includes("text/event-stream")) {
      const reader = upstream.body.getReader();
      let ended = false;
      const stream = new ReadableStream<Uint8Array>({
        async pull(controller) {
          try {
            const item = await reader.read();
            if (ended) return;
            if (item.done) { ended = true; controller.close(); }
            else controller.enqueue(item.value);
          } catch {
            if (!ended) {
              ended = true;
              if (!request.signal.aborted) controller.enqueue(new TextEncoder().encode("event: resync\ndata: {}\n\n"));
              controller.close();
            }
            await reader.cancel().catch(() => {});
          }
        },
        async cancel() { ended = true; await reader.cancel().catch(() => {}); },
      });
      return new Response(stream, { status: upstream.status, headers: responseHeaders });
    }
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch { return Response.json({ code: "customer_api_unavailable", message: "Claims service is unavailable" }, { status: 503 }); }
}

export { proxy as GET, proxy as POST, proxy as PATCH };
