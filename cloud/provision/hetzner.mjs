import { setTimeout as sleep } from "node:timers/promises";
import { isIPv4 } from "node:net";
import { isDeepStrictEqual } from "node:util";
import { cloudInit } from "./init.mjs";

const primary = "nbg1";
const fallback = "fsn1";
const type = "cx33";
// Seconds for which others may keep a name's address.
export const ttl = 60;
const allowed = ({ direction, protocol, port, source_ips }) =>
  [direction, protocol, port, ...source_ips].join(" ");
function cents(item, location) {
  const net = item.prices.find((p) => p.location === location).price_monthly.net;
  if (!/^\d{1,4}(?:\.\d{1,2}0*)?$/.test(net)) throw Error("Unexpected price");
  return Math.round(Number(net) * 100);
}
function identity(server) {
  const ip = server.public_net.ipv4.ip;
  if (!Number.isSafeInteger(server.id) || !isIPv4(ip)) throw Error();
  return { id: server.id, ip, status: server.status };
}

export class PurchaseRefused extends Error {}

export class Hetzner {
  constructor(config, call) {
    this.config = config;
    this.call =
      call ??
      (async (path, body, method = body ? "POST" : "GET") => {
        const response = await fetch("https://api.hetzner.cloud/v1" + path, {
          method,
          headers: {
            authorization: "Bearer " + config.hosting,
            "content-type": "application/json",
          },
          body: JSON.stringify(body),
          redirect: "error",
          signal: AbortSignal.timeout(20000),
        });
        if (response.status === 404 && method === "GET" && /^\/servers\/\d+$/.test(path))
          return { server: null };
        if (
          method === "POST" &&
          path === "/servers" &&
          response.status >= 400 &&
          response.status !== 408 &&
          response.status < 500
        )
          throw new PurchaseRefused();
        if (response.status === 404 && method === "GET" && path.startsWith("/zones/"))
          return { rrset: null };
        if (!response.ok) throw Error("Hosting request failed");
        return response.json();
      });
  }
  async wait(resource, action) {
    for (let i = 0; i < 30; i++) {
      if (action.status === "success") return;
      if (action.status !== "running" || !Number.isSafeInteger(action.id)) throw Error();
      await sleep(500);
      ({ action } = await this.call("/" + resource + "/actions/" + action.id));
    }
    throw Error("Provider action timed out");
  }
  // Only a whole list says that something is not there.
  async list(path, field) {
    const { [field]: items, meta } = await this.call(path);
    if (!Array.isArray(items) || meta?.pagination?.next_page) throw Error("Incomplete answer");
    return items;
  }
  async dns({ generation, zone, ip }, create) {
    const base = "/zones/" + zone + "/rrsets";
    // A name that is still being made is not there yet.
    if (
      !create &&
      (await this.list("/zones/" + zone + "/actions?status=running", "actions")).length
    )
      throw Error("Zone is changing");
    for (const name of [generation, "*." + generation]) {
      const path = base + "/" + name + "/A";
      const { rrset } = await this.call(path);
      const targets = rrset === null ? [] : rrset.records.map((record) => record.value);
      if (rrset && !(targets.length && targets.every(isIPv4))) throw Error("Incomplete answer");
      const ours = targets.length === 1 && targets[0] === ip;
      if (!ours && (create ? rrset : targets.includes(ip))) throw Error("Unexpected DNS target");
      // Each name is judged by itself: one that points elsewhere now is not deleted.
      if (ours === create) continue;
      const { action } = create
        ? await this.call(base, { name, type: "A", ttl, records: [{ value: ip }] })
        : await this.call(path, undefined, "DELETE");
      await this.wait("zones", action);
    }
  }
  async price() {
    const { pricing } = await this.call("/pricing");
    if (pricing.currency !== "EUR") throw Error();
    const server = pricing.server_types.find((s) => s.name === type);
    const ipv4 = pricing.primary_ips.find((s) => s.type === "ipv4");
    const total = (location) => cents(server, location) + cents(ipv4, location);
    const quote = total(primary);
    if (total(fallback) !== quote) throw Error("German prices differ");
    return quote;
  }
  async find({ generation }) {
    const servers = await this.list(
      "/servers?label_selector=generation%3D" + generation,
      "servers",
    );
    if (servers.length === 0) return null;
    if (servers.length !== 1 || servers[0].labels.generation !== generation) throw Error();
    return identity(servers[0]);
  }
  async inventory() {
    return new Set((await this.list("/servers?per_page=50", "servers")).map((s) => s.id));
  }
  async power({ vm }, on) {
    await this.call("/servers/" + vm + "/actions/" + (on ? "poweron" : "poweroff"), {});
  }
  async exists({ vm }) {
    const { server } = await this.call("/servers/" + vm);
    if (server !== null && server.id !== vm) throw Error();
    return server !== null;
  }
  async remove({ vm }) {
    await this.call("/servers/" + vm, undefined, "DELETE");
  }
  async prepare(order) {
    const { address, key } = this.config;
    const data = cloudInit(this.config, order);
    const name = "1ma-controller";
    const { ssh_keys } = await this.call("/ssh_keys?name=" + name);
    const ssh = ssh_keys[0] ?? (await this.call("/ssh_keys", { name, public_key: key })).ssh_key;
    if (ssh_keys.length && ssh.public_key.trim().split(/\s+/).slice(0, 2).join(" ") !== key)
      throw Error();
    const rules = [
      ["22", address + "/32"],
      ["443", "0.0.0.0/0"],
    ].map(([port, from]) => ({ direction: "in", protocol: "tcp", port, source_ips: [from] }));
    const { firewalls } = await this.call("/firewalls?name=1ma-company");
    let [firewall] = firewalls;
    if (!firewall) {
      const created = await this.call("/firewalls", { name: "1ma-company", rules });
      for (const action of created.actions) await this.wait("firewalls", action);
      ({ firewall } = created);
    } else if (
      !isDeepStrictEqual(firewall.rules.map(allowed).toSorted(), rules.map(allowed).toSorted())
    )
      throw Error("Unexpected firewall rules");
    return {
      name: "company-" + order.generation,
      server_type: type,
      location: primary,
      image: "ubuntu-24.04",
      labels: { generation: order.generation },
      firewalls: [{ firewall: firewall.id }],
      ssh_keys: [ssh.id],
      public_net: { enable_ipv4: true, enable_ipv6: false },
      user_data: data,
    };
  }
  async create(order, request) {
    if (request.labels.generation !== order.generation) throw Error();
    if (this.config.operatorKey) {
      try {
        const key = this.config.operatorKey(order);
        request.user_data = cloudInit({ ...this.config, key }, order);
      } catch {
        throw new PurchaseRefused();
      }
    }
    try {
      return identity((await this.call("/servers", request)).server);
    } catch (error) {
      if (!(error instanceof PurchaseRefused) || request.location !== primary) throw error;
      return identity((await this.call("/servers", { ...request, location: fallback })).server);
    }
  }
}
