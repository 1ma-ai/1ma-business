import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { channel } from "node:diagnostics_channel";
import { renameSync, writeFileSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { BOT_USER } from "../../core/e2e/bots/telegram.mjs";

const sudo = (...args) => execFileSync("sudo", args, { encoding: "utf8" }).trim();
const system = (...args) => sudo("systemctl", ...args);
const root = "/opt/company/";
const selected = () => sudo("readlink", "-f", root + "current");
const record = (value) =>
  sudo(
    "-u",
    "cloud-service",
    "python3",
    "-I",
    "-c",
    `
import sqlite3, sys
db = sqlite3.connect("file:/var/lib/1ma/data/record.db?mode=rwc", uri=True)
if len(sys.argv)>1:
    db.execute("create table if not exists records(value text)")
    db.execute("insert into records values(?)",(sys.argv[1],))
    db.commit()
print(db.execute("select value from records order by rowid desc limit 1").fetchone()[0])
`,
    ...(value ? [value] : []),
  );

export async function refuse(directory, operation) {
  const marker = join(directory, "promotion.json");
  renameSync(marker, marker + ".held");
  try {
    await operation();
  } finally {
    renameSync(marker + ".held", marker);
  }
  const file = join(directory, "opencode");
  const original = readFileSync(file);
  try {
    writeFileSync(file, "tampered");
    await operation();
  } finally {
    writeFileSync(file, original);
  }
}

export async function exerciseUpdates(controller, request, telegram, first, next, target) {
  assert.equal(process.env.GITHUB_ACTIONS, "true");
  const old = selected();
  assert.equal(old, root + "releases/" + controller.desired.serviceDigest);
  const check = async (state = "ok") => {
    assert.equal(system("is-active", "1ma-health.timer"), "active");
    system("start", "1ma-health.service");
    const { health } = await request("status");
    assert.equal(health.checks.telegram.count, 1);
    assert.equal(health.checks.telegram.code, state);
    assert.equal(system("is-active", "company.service"), "active");
  };
  // The pages and the company files come from the release that is selected, not from the one before it.
  const pages = () => {
    const curl = "curl -qsS --max-time 60 -o /dev/null -w %{http_code}".split(" ");
    const page = ["--unix-socket", "/run/1ma-entry.sock", "http://localhost/join"];
    assert.equal(sudo(...curl, ...page), "200");
    const pid = system("show", "-p", "MainPID", "--value", "1ma-entry.service");
    assert.equal(sudo("readlink", "-f", "/proc/" + pid + "/exe"), selected() + "/service/bin/node");
    assert.equal(system("is-active", "1ma-team.service"), "active");
    const files = system("show", "-p", "MainPID", "--value", "1ma-team.service");
    assert.equal(sudo("readlink", "-f", "/proc/" + files + "/cwd"), selected() + "/service/team");
    const web = system("show", "-p", "MainPID", "--value", "1ma-web.service");
    assert.equal(
      sudo("readlink", "-f", "/proc/" + web + "/exe"),
      selected() + "/service/cloud/web/caddy",
    );
  };
  const fixture = (...args) => sudo("bash", "cloud/provision/update-fixture", ...args);
  if (process.env.UPDATES === "people") {
    const { exercisePause } = await import("./people-update-smoke.mjs");
    return exercisePause({ fixture, system, sudo, request });
  }
  const persons = () =>
    system("list-units", "--plain", "--no-legend", "--state=active", "1ma-person@*.service")
      .split("\n")
      .filter(Boolean)
      .map((line) => line.split(" ")[0]);
  // Both parts of a person's 1ma, by where their process has them mounted from.
  const runsFrom = (unit) => {
    const pid = system("show", "-p", "MainPID", "--value", unit);
    const mounts = sudo("cat", "/proc/" + pid + "/mountinfo").split("\n");
    return ["/opt/1ma", "/opt/1ma-opencode"].map((place) => {
      const [, , , from] = mounts.map((line) => line.split(" ")).find((row) => row[4] === place);
      return from;
    });
  };
  const everybodyRunsFrom = (release) => {
    const units = persons();
    assert.ok(units.length);
    for (const unit of units)
      assert.deepEqual(runsFrom(unit), [release + "/service", release + "/worker/opencode"]);
  };
  // The second release has two timers more, one timer less and another limit for the proxy.
  const units = (second) => {
    const isActive = (unit) =>
      system("list-units", "--plain", "--no-legend", unit).includes(" active ");
    for (const unit of ["1ma-next.timer", "1ma-people-next.timer"]) {
      assert.equal(isActive(unit), second, unit);
      sudo("test", ...(second ? [] : ["!"]), "-L", "/etc/systemd/system/" + unit);
    }
    assert.equal(isActive("1ma-backup.timer"), !second);
    const tasks = system("show", "-p", "TasksMax", "--value", "1ma-proxy.service");
    assert.equal(tasks, second ? "65" : "64");
    assert.equal(sudo("readlink", "-f", root + "people"), selected());
  };
  const releases = () => sudo("ls", root + "releases").split("\n");
  let active = 0,
    peak = 0;
  const observe = ({ request, response }) => {
    if (!request.url.endsWith("/getUpdates")) return;
    peak = Math.max(peak, ++active);
    response.once("close", () => active--);
  };
  const events = channel("http.server.request.start");
  events.subscribe(observe);
  try {
    pages();
    units(false);
    everybodyRunsFrom(old);
    assert.equal(record("before"), "before");
    sudo("-u", "1ma-worker", "touch", "/var/lib/1ma-worker/update-retained");
    const order = controller.get("lipa");
    await refuse(first, () => assert.rejects(controller.install(order, {})));
    controller.desired = { ...controller.desired, ...target };
    await refuse(next, async () =>
      assert.equal((await request("update")).reason, "release_invalid"),
    );
    assert.equal(selected(), old);
    fixture("observe");
    const unused = root + "releases/" + "f".repeat(64);
    sudo("mkdir", unused);
    const update = await request("update");
    assert.equal(update.result, "updated", JSON.stringify(update));
    await check();
    assert.equal(selected(), root + "releases/" + target.serviceDigest);
    pages();
    units(true);
    everybodyRunsFrom(selected());
    assert.equal(releases().length, 2);
    assert.equal(fixture("checkpoints"), "1");
    sudo("test", "-d", old);
    sudo("test", "-f", "/var/lib/1ma-worker/update-retained");
    assert.equal(record(), "before");
    assert.equal(sudo("cat", root + "service/build-id"), "second");
    assert.equal((await request("update")).result, "skipped");
    console.log("Verified second release and retained the prior release and record");
    record("later");
    assert.equal((await request("rollback")).reason, "no_previous");
    fixture("nobody");
    await refuse(first, async () =>
      assert.equal((await request("rollback")).reason, "release_invalid"),
    );
    const entry = old + "/service/service.mjs";
    sudo("mv", entry, entry + ".held");
    try {
      assert.equal((await request("rollback")).reason, "release_invalid");
    } finally {
      sudo("mv", entry + ".held", entry);
    }
    assert.equal(record(), "later");
    system("stop", "1ma-team.service");
    const [person] = persons();
    fixture("person", person);
    const rollback = await request("rollback");
    fixture("nobody-back");
    assert.equal(rollback.result, "rolled_back", JSON.stringify(rollback));
    // One person could not restart, so nothing that may still be used is deleted.
    assert.equal(releases().length, 2);
    sudo("test", "-f", "/var/lib/1ma-backup/people-moved");
    fixture("person-back", person);
    units(false);
    everybodyRunsFrom(old);
    await check("paused");
    assert.equal(selected(), old);
    pages();
    assert.equal(record(), "before");
    // The administrator is the same as in the copy, which `resume` finds out by itself.
    sudo("test", "-f", "/var/lib/1ma-backup/unproven");
    assert.equal((await request("resume")).ok, true);
    sudo("test", "!", "-e", "/var/lib/1ma-backup/unproven");
    console.log(
      "Rejected missing promotion and tampering, restored previous release and data on hold",
    );
    record("last");
    fixture("units");
    assert.equal((await request("update")).reason, "update_failed");
    fixture("units-back");
    await check();
    assert.equal(selected(), old);
    units(false);
    pages();
    console.log("A candidate whose units cannot be linked returns to the old release");
    fixture("entrance");
    assert.throws(() => sudo("/opt/company/bootstrap"));
    assert.equal((await request("update")).reason, "update_failed");
    await check();
    assert.equal(selected(), old);
    assert.equal(record(), "last");
    fixture("entrance-back");
    sudo("/opt/company/bootstrap");
    pages();
    console.log(
      "Without its pages a server is not ready and a candidate returns to the old release",
    );
    fixture("files");
    assert.equal((await request("update")).reason, "update_failed");
    fixture("files-back");
    await check();
    assert.equal(selected(), old);
    assert.equal(record(), "last");
    pages();
    console.log("So does a candidate whose company files do not answer, and the old ones do");
    fixture("fail", person);
    controller.db.prepare("insert into orders values(?,?,?)").run(
      "other",
      "another",
      JSON.stringify({
        ...controller.get("lipa"),
        company: "another",
        requestId: "other",
        generation: "b".repeat(32),
      }),
    );
    const failed = await controller.request({ op: "rollout" });
    assert.equal(sudo("cat", "/run/update-migrated"), "yes");
    console.log("The candidate dropped the table and failed startup");
    assert.equal(sudo("cat", "/run/update-restarted"), "yes");
    everybodyRunsFrom(old);
    units(false);
    assert.equal(system("is-active", "1ma-health.timer"), "active");
    assert.deepEqual(failed.results, [{ company: "lipa", result: "update_failed" }]);
    controller.db.prepare("delete from orders where id='other'").run();
    await check();
    assert.equal(selected(), old);
    pages();
    assert.equal(record(), "last");
    sudo("test", "!", "-e", "/var/lib/1ma-backup/unproven");
    fixture("verify");
    const replies = () =>
      telegram
        .sent()
        .filter((c) => c.params.chat_id === -555 && c.params.text?.includes("120 minutes")).length;
    const before = replies();
    telegram.sendIn(
      { id: -555, type: "group", title: "Team" },
      { id: 5006, is_bot: false, first_name: "Staff", language_code: "en" },
      "@" + BOT_USER.username + " How many minutes in two hours?",
    );
    for (let n = 0; n < 360 && replies() === before; n++) await sleep(250);
    assert.ok(replies() > before);
    assert.equal(peak, 1);
    console.log(
      "Stopped after the canary, undid the migration and answered staff from the old release",
    );
  } finally {
    events.unsubscribe(observe);
  }
}
