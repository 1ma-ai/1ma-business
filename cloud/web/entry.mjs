// The pages of the company's address and what their buttons ask the people helper.
import { addAbortListener } from "node:events";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { connect } from "node:net";
import { load, page } from "./page.mjs";

const isToken = (value) => typeof value === "string" && /^[a-f0-9]{64}$/.test(value);
const cookie = "__Host-team";
// Each request to the helper starts a process of its own, and has its place until
// that process ends.
const most = 8;
const standings = ["invited", "joined", "removed"];

// When the sender has gone the helper sees the end of its input, and ends at once
// unless the operation has begun.
export function ask(req, sender, path = "/run/1ma-people.sock") {
  return new Promise((resolve, reject) => {
    let text = "";
    const socket = connect(path);
    socket.write(JSON.stringify(req) + "\n");
    addAbortListener(sender, () => socket.end());
    socket
      .setEncoding("utf8")
      .on("data", (chunk) => (text += chunk))
      .on("error", reject)
      .on("end", () => {
        try {
          resolve(JSON.parse(text));
        } catch (error) {
          reject(error);
        }
      });
  });
}

function shown({ admin, people }, now = Date.now()) {
  return people
    .filter(
      ({ state, standing, eraseAt }) =>
        state !== "erasing" && state !== "erased" && !(standing === "removed" && eraseAt <= now),
    )
    .map(({ slug, name, standing, eraseAt }) => ({
      slug,
      name,
      admin: slug === admin,
      standing,
      ...(standing === "removed" && { days: Math.ceil((eraseAt - now) / 86400000) }),
    }))
    .toSorted((a, b) => b.admin - a.admin || (a.days !== undefined) - (b.days !== undefined));
}

// Whether the browser takes the small copy. A weight of 0 says no.
const takesBrotli = (header = "") =>
  header
    .toLowerCase()
    .split(",")
    .map((one) => one.split(";").map((part) => part.trim()))
    .some(([coding, ...rest]) => coding === "br" && !rest.some((one) => /^q=0(\.0*)?$/.test(one)));

export function entry({ host, company, pages, helper = ask }) {
  const origin = "https://" + host;
  const joined = (invite) => `${origin}/join#${invite}`;
  const inside = ({ slug, code }) =>
    `https://${slug}.${host}/pair#code=${encodeURIComponent(code)}`;
  let running = 0;

  async function call(req, sender) {
    if (running >= most) return { error: "Unavailable" };
    running++;
    try {
      return await helper(req, sender);
    } catch {
      return { error: "Unavailable" };
    } finally {
      running--;
    }
  }
  async function join({ invite }, sender) {
    if (!isToken(invite)) return { error: "Denied" };
    const reply = await call({ verb: "redeem", invite }, sender);
    if (reply.error) return reply;
    return reply.session ? { url: "/team", session: reply.session } : { url: inside(reply) };
  }
  async function team({ verb, slug, name, key, standing }, session, sender) {
    const text = [verb, slug, name, key].every(
      (field) => field === undefined || typeof field === "string",
    );
    if (!session || !text || (verb === "link" && !standings.includes(standing)))
      return { error: "Denied" };
    const fields = {
      list: {},
      open: {},
      add: { name },
      link: { slug, standing },
      remove: { slug },
      key: { key },
    };
    if (!Object.hasOwn(fields, verb)) return { error: "Denied" };
    const reply = await call({ verb, session, ...fields[verb] }, sender);
    if (reply.error) return reply;
    if (verb === "list") return { people: shown(reply), key: reply.key };
    if (verb === "open") return { url: inside(reply) };
    return reply.invite ? { invite: joined(reply.invite) } : {};
  }

  async function answer(req, res) {
    const send = (status, body = "", headers = {}) => {
      res.writeHead(status, {
        "cache-control": "no-store",
        "referrer-policy": "no-referrer",
        "strict-transport-security": "max-age=31536000",
        "x-content-type-options": "nosniff",
        connection: "close",
        ...headers,
      });
      res.end(body);
    };
    const sender = new AbortController();
    res.on("close", () => sender.abort());
    const path = req.url.split("?")[0];
    const file = ["GET", "HEAD"].includes(req.method) && pages.files.get(path);
    if (file) {
      const small = file.small && takesBrotli(req.headers["accept-encoding"]);
      // No length is given: Caddy then passes the file on at once and is done with it.
      // Otherwise it can write to the connection again a minute later, and then
      // notices a lost browser much later than the keepalive would.
      return send(200, small ? file.small : file.body, {
        "content-type": file.type,
        // The name changes with the content.
        "cache-control": "public, max-age=31536000, immutable",
        ...(file.small && { vary: "accept-encoding" }),
        ...(small && { "content-encoding": "br" }),
      });
    }
    // Caddy sends everything on the address of somebody removed here.
    if (!["/join", "/team", "/ended"].includes(path)) return send(404);
    if (path === "/ended" || req.method === "GET" || req.method === "HEAD") {
      const { csp, html } = page(path.slice(1), company, pages);
      return send(path === "/ended" ? 403 : 200, html, {
        "content-type": "text/html; charset=utf-8",
        "content-security-policy": csp,
      });
    }
    if (req.method !== "POST") return send(405);
    let body = "";
    try {
      for await (const chunk of req.setEncoding("utf8").iterator({ destroyOnReturn: false })) {
        body += chunk;
        if (body.length > 2048) return send(413);
      }
      // Everybody's own 1ma is the same site for the browser, so only the origin tells.
      // Answered when the body is here: Caddy may still be sending it.
      if (req.headers.origin !== origin || req.headers["content-type"] !== "application/json")
        return send(403);
      body = JSON.parse(body);
    } catch {
      return send(400);
    }
    const session = req.headers.cookie
      ?.split("; ")
      .find((part) => part.startsWith(cookie + "="))
      ?.slice(cookie.length + 1);
    const { session: fresh, ...reply } = await (path === "/join"
      ? join(body ?? {}, sender.signal)
      : team(body ?? {}, isToken(session) && session, sender.signal));
    send(reply.error ? 400 : 200, JSON.stringify(reply), {
      "content-type": "application/json",
      ...(fresh && {
        "set-cookie": `${cookie}=${fresh}; Max-Age=2592000; Path=/; Secure; HttpOnly; SameSite=Strict`,
      }),
    });
  }
  return createServer({ requestTimeout: 15000, headersTimeout: 10000 }, (req, res) =>
    // Whatever fails here is the failure of this one request.
    answer(req, res).catch(() => res.destroy()),
  );
}

if (import.meta.main) {
  // A request can hold a key or a link, so no error is ever printed.
  process.on("uncaughtException", () => {
    console.error("1ma: the entrance's pages stopped");
    process.exit(1);
  });
  const [host, company] = ["host", "company"].map((name) =>
    readFileSync("/etc/1ma-people/" + name, "utf8").trim(),
  );
  const pages = load(new URL("pages/dist/", import.meta.url));
  entry({ host, company, pages }).listen({ fd: 3 });
}
