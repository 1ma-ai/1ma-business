import { createServer } from "node:http";
import { timingSafeEqual } from "node:crypto";

// The loopback fetch client times out after five silent minutes, even with a
// longer abort deadline. Whitespace keeps one JSON response open for these.
export const slow = [
  "promote",
  "update",
  "rollback",
  "rollout",
  "backup_now",
  "recover_data",
  "admin_link",
  "change_responsible",
];

export function api(token, controller) {
  if (!token) throw Error("Missing controller token");
  const expected = Buffer.from("Bearer " + token);
  return createServer({ requestTimeout: 10000 }, async (req, res) => {
    res.setHeader("content-type", "application/json");
    res.setHeader("cache-control", "no-store");
    try {
      const auth = Buffer.from(req.headers.authorization ?? "");
      if (req.url !== "/v1" || auth.length !== expected.length || !timingSafeEqual(auth, expected))
        throw Error();
      if (req.method !== "POST" || req.headers["content-type"] !== "application/json")
        throw Error();
      const chunks = [];
      let size = 0;
      for await (const chunk of req) {
        size += chunk.length;
        if (size > 10240) throw Error();
        chunks.push(chunk);
      }
      const input = JSON.parse(Buffer.concat(chunks).toString());
      if (size > 1024 && !["connector_add", "ai_key"].includes(input?.op)) throw Error();
      const heartbeat = slow.includes(input?.op)
        ? setInterval(() => res.write(" "), 60000)
        : undefined;
      try {
        const result = await controller.request(input);
        res.end(JSON.stringify(result ?? {}));
      } finally {
        clearInterval(heartbeat);
      }
    } catch {
      if (!res.headersSent) res.writeHead(403);
      res.end("{}");
    }
  });
}
