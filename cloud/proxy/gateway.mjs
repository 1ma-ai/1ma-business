import { createHash, timingSafeEqual } from "node:crypto";
import { readFileSync, renameSync, writeFileSync } from "node:fs";

import { completion } from "./stream.mjs";

const route = "/v1/chat/completions";
const count = (n) => Number.isSafeInteger(n) && n >= 0;
const validKey = (value) => typeof value === "string" && /^[!-~]{12,512}$/u.test(value);

export async function bounded(source, max) {
  const chunks = [];
  for await (const chunk of source) {
    max -= chunk.length;
    if (max < 0) throw Error("Oversize");
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

export function modelLimit({ context }) {
  // Leave room for the prompt on smaller combined windows.
  return { context, output: Math.max(1, Math.min(8192, Math.floor(context / 2))) };
}

export function reservation(policy, cap = modelLimit(policy).output) {
  const { context, input, output } = policy;
  return context * input + Math.min(context, cap) * Math.max(0, output - input);
}

function textPart(part) {
  if (part?.type === "text" && typeof part.text === "string") return part;
  if (
    part?.type === "image_url" &&
    typeof part.image_url?.url === "string" &&
    /^data:image\/(?:jpeg|png|gif|webp);base64,[A-Za-z0-9+/]+={0,2}$/u.test(part.image_url.url)
  )
    return { type: "text", text: "[This assistant cannot view the attached image.]" };
  if (
    part?.type === "file" &&
    typeof part.file?.filename === "string" &&
    part.file.filename &&
    typeof part.file.file_data === "string" &&
    /^data:application\/pdf;base64,[A-Za-z0-9+/]+={0,2}$/u.test(part.file.file_data)
  )
    return { type: "text", text: "[Use pdftotext to read the attached PDF.]" };
}

function payload(policy, body) {
  if (!Array.isArray(body.messages) || !body.messages.length) return;
  const mistral = new URL(policy.endpoint).hostname === "api.mistral.ai";
  const messages = [];
  for (const message of body.messages) {
    if (!["system", "user", "assistant", "tool"].includes(message?.role)) return;
    let { content } = message;
    if (Array.isArray(content)) {
      content = content.map(textPart);
      if (content.includes(undefined)) return;
    } else if (
      typeof content !== "string" &&
      !(message.role === "assistant" && Array.isArray(message.tool_calls) && content == null)
    )
      return;
    if (mistral && message.role === "assistant" && "reasoning_content" in message) {
      const { reasoning_content, ...rest } = message;
      if (reasoning_content != null && typeof reasoning_content !== "string") return;
      if (reasoning_content) {
        const answer = Array.isArray(content)
          ? content
          : content
            ? [{ type: "text", text: content }]
            : [];
        content = [
          { type: "thinking", thinking: [{ type: "text", text: reasoning_content }] },
          ...answer,
        ];
      }
      messages.push({ ...rest, content });
    } else messages.push({ ...message, content });
  }
  if (
    body.tools !== undefined &&
    (!Array.isArray(body.tools) || !body.tools.every((t) => t?.type === "function"))
  )
    return;
  const cap = modelLimit(policy).output;
  const result = {
    model: policy.model,
    messages,
    tools: body.tools,
    max_tokens:
      count(body.max_tokens) && body.max_tokens > 0 ? Math.min(body.max_tokens, cap) : cap,
  };
  for (const k of ["temperature", "top_p", "frequency_penalty", "presence_penalty"]) {
    if (Number.isFinite(body[k])) result[k] = body[k];
  }
  return result;
}

const messages = {
  missing: "No AI key yet. Ask your administrator.",
  refused: "The AI key doesn’t work. Ask your administrator.",
  limit: "Your company has reached its monthly AI limit. Ask your administrator.",
  offline: "The AI isn’t responding. Try again later.",
  busy: "The AI isn’t responding. Try again later.",
};
function failure(status, name, headers) {
  return {
    status,
    type: "application/json",
    body: JSON.stringify({ error: { message: messages[name] } }),
    headers,
  };
}
function busy(delay) {
  return failure(429, "busy", { "retry-after": /^\d{1,4}$/u.test(delay) ? delay : "1" });
}

export class Gateway {
  active = new Map();
  peopleActive = 0;
  reserved = 0;
  constructor(db, policy, worker, send = fetch, file, people = "/run/1ma-model-people") {
    const { endpoint, context, input, output, limit, model } = policy;
    const url = new URL(endpoint);
    if (
      url.protocol !== "https:" ||
      url.username ||
      url.password ||
      url.search ||
      url.hash ||
      !url.pathname.endsWith(route.slice(3)) ||
      typeof model !== "string" ||
      !model ||
      !validKey(worker) ||
      ![context, input, output, limit, context * Math.max(input, output)].every(
        (v) => count(v) && v > 0,
      )
    )
      throw Error("Invalid policy");
    this.policy = policy;
    this.worker = Buffer.from("Bearer " + worker);
    this.send = send;
    this.file = file;
    this.people = people;
    if (file) {
      try {
        this.key = readFileSync(file, "utf8");
      } catch (error) {
        if (error.code !== "ENOENT") throw error;
      }
    }
    this.db = db;
    db.exec("PRAGMA busy_timeout = 2000");
    db.exec(`CREATE TABLE IF NOT EXISTS usage(
    time TEXT NOT NULL, slug TEXT NOT NULL DEFAULT '', model TEXT NOT NULL, purpose TEXT NOT NULL, input INTEGER, output INTEGER,
    cost INTEGER NOT NULL, outcome TEXT NOT NULL) STRICT;
    CREATE INDEX IF NOT EXISTS by_time ON usage(time)`);
  }
  save(key) {
    if (!validKey(key)) throw Error("Invalid key");
    if (this.file) {
      writeFileSync(this.file + ".new", key, { mode: 0o600, flush: true });
      renameSync(this.file + ".new", this.file);
    }
    this.key = key;
  }
  state() {
    const latest = this.db
      .prepare(
        // A refused check was of another key: only a checked and saved one replaces ours.
        `SELECT outcome FROM usage WHERE outcome='ok' OR outcome='key-refused' AND purpose<>'setup'
        ORDER BY rowid DESC LIMIT 1`,
      )
      .get();
    return {
      provider: this.policy.provider,
      connected: !!this.key,
      lastRefused: latest?.outcome === "key-refused",
      limitReached: this.spent(reservation(this.policy)),
    };
  }
  // Room that only running calls hold comes back, spent money does not.
  spent(ceiling, month = new Date().toISOString().slice(0, 7)) {
    const { spent } = this.db
      .prepare("SELECT coalesce(sum(cost),0) AS spent FROM usage WHERE time>=? AND time<?")
      .get(month, month + "Z");
    return spent - this.reserved + ceiling > this.policy.limit;
  }
  async probe(key) {
    if (!validKey(key)) return 422;
    const result = await this.complete(
      key,
      { model: this.policy.model, messages: [{ role: "user", content: "Hi" }], max_tokens: 1 },
      "setup",
      "",
    );
    // Anything but these three says nothing about the key.
    return { 200: 204, 402: 429, 424: 422 }[result.status] ?? 503;
  }
  async verify(key) {
    return (await this.probe(key)) === 204;
  }
  identify(authorization) {
    if (!authorization?.startsWith("Bearer ")) return;
    const auth = Buffer.from(authorization);
    if (auth.length === this.worker.length && timingSafeEqual(auth, this.worker)) return "";
    const key = authorization.slice(7);
    if (!/^[a-f0-9]{64}$/u.test(key)) return;
    const hash = createHash("sha256").update(key).digest("hex");
    try {
      const slug = readFileSync(this.people + "/" + hash, "utf8");
      if (/^[a-z][a-z0-9]{7}$/u.test(slug)) return slug;
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    }
  }
  async chat(url, authorization, body, emit) {
    const slug = this.identify(authorization);
    if (url !== route || slug === undefined) return { status: 403 };
    const n = this.active.get(slug) ?? 0;
    if (slug ? n >= 4 || this.peopleActive >= 24 : n >= 32) return busy();
    if (!this.key) return failure(424, "missing");
    this.active.set(slug, n + 1);
    if (slug) this.peopleActive++;
    try {
      if (typeof body === "function") {
        body = await body((slug ? 16 : 2) * 1024 * 1024);
        if (slug && this.identify(authorization) !== slug) return { status: 403 };
      }
      if (body?.model !== "company") return { status: 400 };
      const data = payload(this.policy, body);
      if (!data) return { status: 400 };
      return await this.complete(
        this.key,
        data,
        "chat",
        slug,
        body.stream === true ? emit : undefined,
      );
    } finally {
      if (slug) this.peopleActive--;
      const left = this.active.get(slug) - 1;
      if (left) this.active.set(slug, left);
      else this.active.delete(slug);
    }
  }
  upstream(data, signal) {
    const { key, request } = data;
    return this.send(this.policy.endpoint, {
      method: "POST",
      headers: { authorization: "Bearer " + key, "content-type": "application/json" },
      redirect: "manual",
      signal,
      body: JSON.stringify({ ...request, stream: true, stream_options: { include_usage: true } }),
    });
  }
  async complete(key, data, purpose, slug, emit) {
    const { model, context, input, output, limit } = this.policy;
    const ceiling = reservation(this.policy, data.max_tokens);
    const time = new Date().toISOString();
    const month = time.slice(0, 7);
    const reserve = this.db.prepare(`INSERT INTO usage(time,slug,model,purpose,cost,outcome)
      SELECT ?,?,?,?,?,'reserved' WHERE
      (SELECT coalesce(sum(cost),0) FROM usage WHERE time>=? AND time<?) <= ?`);
    const { changes, lastInsertRowid: id } = reserve.run(
      time,
      slug,
      model,
      purpose,
      ceiling,
      month,
      month + "Z",
      limit - ceiling,
    );
    if (!changes) {
      // A key check has no retry of its own, so it always gets the limit.
      if (purpose === "chat" && !this.spent(ceiling, month)) return busy();
      return failure(402, "limit");
    }
    const refused = (outcome = "refused") =>
      this.db.prepare("UPDATE usage SET cost=0,outcome=? WHERE rowid=?").run(outcome, id);
    let response;
    this.reserved += ceiling;
    try {
      response = await this.upstream({ key, request: data }, AbortSignal.timeout(280000));
      if (!response.ok) {
        const { status } = response;
        await response.body?.cancel().catch(() => {});
        if (status === 504 || status === 524) throw Error("Gateway timeout");
        if (status === 401 || status === 403) {
          refused("key-refused");
          return failure(424, "refused");
        }
        refused();
        if (status === 429) return busy(response.headers.get("retry-after"));
        return failure(503, "offline", status < 500 ? { "x-should-retry": "false" } : undefined);
      }
      const { usage, body } = await completion(response.body, key, id, emit);
      const { prompt_tokens: p, completion_tokens: c } = usage;
      const measured = p * input + c * output;
      const cost = p + c > context || c > data.max_tokens ? Math.max(measured, ceiling) : measured;
      this.db
        .prepare("UPDATE usage SET input=?,output=?,cost=?,outcome='ok' WHERE rowid=?")
        .run(p, c, cost, id);
      return { status: 200, type: emit ? "text/event-stream" : "application/json", body };
    } catch (error) {
      if (
        !response &&
        [
          "ECONNREFUSED",
          "ENOTFOUND",
          "EAI_AGAIN",
          "ENETUNREACH",
          "UND_ERR_CONNECT_TIMEOUT",
        ].includes(error.cause?.code)
      ) {
        refused();
        return failure(503, "offline");
      }
      this.db.prepare("UPDATE usage SET outcome='unknown' WHERE rowid=?").run(id);
      return failure(503, "offline", { "x-should-retry": "false" });
    } finally {
      this.reserved -= ceiling;
    }
  }
}
