import { BOT_USER } from "../../core/e2e/bots/telegram.mjs";
import { execFileSync, spawnSync } from "node:child_process";
import { appendFileSync, readFileSync, writeFileSync } from "node:fs";
import assert from "node:assert/strict";
import { setTimeout as sleep } from "node:timers/promises";

export async function exercisePause(vm, controller, old, everybodyRunsFrom) {
  const { fixture, system, sudo, request } = vm;
  const [a, b] = Object.keys(JSON.parse(sudo("cat", "/var/lib/1ma-people/registry.json")).people);
  const unit = (slug) => "1ma-person@" + slug + ".service";
  const pid = () => system("show", "-p", "MainPID", "--value", unit(a));
  const inside = (slug, code) =>
    fixture(
      "inside",
      slug,
      `
      import { BBSdk } from "bb-app";
      import { existsSync, writeFileSync } from "node:fs";
      const sdk = new BBSdk({ baseUrl: "http://127.0.0.1:38886" });
      const projectId = "proj_personal";
      const call = (pluginId, method, input) => sdk.plugins.callRpc({
        pluginId, method, input, outputSchema: { parse: value => value }
      });
      const limit = "concurrency-limit";
      const get = () => call(limit, "getConfiguration", null);
      const on = async id => (await sdk.plugins.list()).plugins.find(p => p.id === id).enabled;
      ${code}`,
    );
  const until = async (label, check) => {
    for (let n = 0; n < 90; n++, await sleep(1000)) if (check()) return;
    assert.fail(label);
  };
  const chat = () =>
    inside(
      a,
      `console.log((await sdk.threads.spawn({projectId, prompt:"How many minutes in two hours?",
      environment:{type:"project-default"},permissionMode:"full"})).id)`,
    );
  const answered = (id) =>
    until("answer", () =>
      inside(a, `console.log((await sdk.threads.output({threadId:"${id}"})).output)`).includes(
        "120 minutes",
      ),
    );
  const pause = () => JSON.parse(fixture("pause"));
  const busy = (n) => assert.deepEqual(pause(), { result: "turns_busy", busy: n });
  const polling = () => until("polling", () => fixture("state") === "polling");
  await polling();
  const before = pid();
  system("stop", unit(b));
  system("kill", "-s", "SIGSTOP", unit(a));
  busy(1);
  system("kill", "-s", "SIGCONT", unit(a));
  assert.equal(pid(), before);
  console.log("One stopped peer and one live unanswered server, resumed without restart");

  await polling();
  fixture("person", unit(b));
  system("start", "--no-block", unit(b));
  assert.deepEqual(pause(), { skipped: [b] });
  assert.equal(fixture("putback"), "[]");
  fixture("person-back", unit(b));
  await until("started", () =>
    sudo(
      "ls",
      "/proc/" + system("show", "-p", "MainPID", "--value", unit(b)) + "/root/tmp",
    ).includes("1ma-ready"),
  );
  inside(
    b,
    `
    for (const name of ["manual","scheduled"]) {
      const manual = name === "manual";
      const {id} = await call("automations","automations_create",{
        projectId, name, origin:"human", enabled:!manual,
        trigger:{triggerType:"once",runAt:Date.now()+2000},
        execution:{mode:"script",interpreter:"bash",timeoutMs:300000,
          script:"touch /tmp/"+name+"; until test -f /tmp/go; do sleep 1; done; touch /tmp/"+name+"-end"}
      });
      if (manual) await call("automations","automations_run",{projectId,automationId:id});
    }`,
  );
  const scripts = (suffix) =>
    inside(
      b,
      `console.log(["manual","scheduled"].every(name=>existsSync("/tmp/"+name+"${suffix}")))`,
    ) === "true";
  await until("both scripts", () => scripts(""));
  await polling();
  const model = "1ma-person-model@" + a + ".service";
  system("start", model);
  system("kill", "-s", "SIGSTOP", model);
  const turn = chat();
  busy(2);
  system("kill", "-s", "SIGCONT", model);
  inside(b, 'writeFileSync("/tmp/go", "")');
  await until("both scripts finished", () => scripts("-end"));
  await answered(turn);
  console.log("Two people busy, both scripts and the turn finished");

  inside(
    b,
    `
    await call(limit,"setConfiguration",{globalLimit:3,hostOverrides:[{hostId:"test",limit:7}]});
    for (const pluginId of [limit,"automations"]) await sdk.plugins.disable({pluginId});`,
  );
  system("kill", "-s", "SIGKILL", unit(a));
  const start = Date.now();
  fixture("hold");
  await until("second pause", () => sudo("ls", "/run").split("\n").includes("held"));
  assert.notEqual(pid(), before);
  const held = JSON.parse(sudo("cat", "/var/lib/1ma-backup/held.json"));
  assert.equal(held[a].limit, null);
  assert.equal(held[b].limit, 3);
  assert.equal(fixture("state"), "paused");
  const connected = 'console.log((await sdk.hosts.list()).some(h => h.status === "connected"))';
  await until("execution host", () => inside(a, connected) === "true");
  const queued = chat();
  await sleep(3000);
  assert.equal(
    inside(a, `console.log((await sdk.threads.queue.list({threadId:"${queued}"})).length)`),
    "1",
  );
  system("kill", "-s", "SIGKILL", "1ma-apply");
  await until("sweep", () => !sudo("ls", "/var/lib/1ma-backup").includes("held.json"));
  assert.equal(fixture("state"), "paused");
  assert.equal((await request("resume")).ok, true);
  await polling();
  console.log("Pause through recovery in ms", Date.now() - start);
  assert.equal(
    inside(a, "console.log((await get()).globalLimit,await on('automations'))"),
    "null true",
  );
  assert.equal(
    inside(
      b,
      `
    console.log(await on(limit), await on("automations"));
    await sdk.plugins.enable({pluginId:limit});
    const {globalLimit,hostOverrides} = await get();
    console.log(globalLimit,hostOverrides[0].hostId,hostOverrides[0].limit);`,
    ),
    "false false\n3 test 7",
  );
  await answered(queued);
  for (const slug of [a, b])
    assert.equal(system("is-active", "1ma-person-door@" + slug + ".socket"), "active");
  fixture("trials", a, b);
  const path = "/var/lib/1ma-backup";
  const home = (s) => "/var/lib/1ma-homes/" + s;
  const quota = () => {
    const [space, hard, , files, limit] = sudo("quota", "-u", "1ma-p-" + b)
      .split(/\s+/)
      .slice(-5);
    return [space, hard, files, limit];
  };
  const links = process.env.TMPDIR + "/links";
  const session = readFileSync(links, "utf8").split("\n")[1];
  const helper = ["/opt/company/service/bin/node", "/opt/company/service/cloud/people/people.mjs"];
  const team = (verb) => {
    const input = JSON.stringify({ verb, session, slug: b, standing: "removed" }) + "\n";
    return JSON.parse(execFileSync("sudo", helper, { input }));
  };
  const present = (file) => spawnSync("sudo", ["test", "-e", file]).status === 0;
  const beforeQuota = quota();
  const original = () => {
    for (const s of [a, b]) assert.ok(present(home(s) + "/original"));
    assert.ok(present("/srv/company/files/kept"));
    for (const link of ["current", "people"])
      assert.equal(sudo("readlink", "-f", "/opt/company/" + link), old);
    everybodyRunsFrom(old);
  };
  const attempt = async (fault, reason) => {
    fixture("fault", fault);
    const answer = await request("update");
    if (reason) assert.equal(answer.reason, reason);
    else assert.ok(["release_invalid", "unavailable"].includes(answer.reason));
    if (["full", "pause", "person", "return"].includes(fault)) await polling();
  };
  await attempt("full", "no_copy");
  original();
  await attempt("pause");
  await until("sweep after pause", () => !present(path + "/held.json"));
  original();
  assert.equal((await request("update")).reason, "update_failed");
  sudo("-u", "1ma-p-" + b, "touch", home(b) + "/broken");
  await attempt("person", "update_failed");
  assert.ok(!present(path + "/blocked") && !present(path + "/update.json"));
  assert.deepEqual(Object.keys(JSON.parse(sudo("cat", path + "/held.json"))), [b]);
  assert.equal(system("is-active", "1ma-person-door@" + a + ".socket"), "active");
  assert.throws(() => system("is-active", "1ma-person-door@" + b + ".socket"));
  inside(a, "await sdk.threads.list({})");
  sudo("-u", "1ma-p-" + b, "rm", home(b) + "/broken");
  system("reset-failed", unit(b));
  system("restart", unit(b));
  system("restart", "1ma-people-sweep");
  assert.ok(!present(path + "/held.json"));
  const closing = Number(sudo("stat", "-c", "%Y", "/run/closing"));
  const door = "1ma-person-door@" + b + ".socket";
  const opened = system("show", "-p", "ActiveEnterTimestamp", "--value", door);
  const closed = Number(sudo("date", "-d", opened, "+%s")) - closing + 1;
  const paused = Math.ceil(Date.now() / 1000) - closing;
  console.log("Closed seconds, intake paused seconds (upper bounds)", closed, paused);
  fixture("migrated", unit(b));
  original();
  assert.equal(fixture("checkpoints"), "0");
  await attempt("select");
  assert.ok(present(path + "/update.json"));
  system("stop", "1ma-person-net@*.service");
  assert.throws(() => system("start", "1ma-people-sweep"));
  assert.ok(present(path + "/blocked"));
  assert.throws(() => sudo(...helper, "run", a));
  assert.equal(team("list").error, "Updating, try again in a few minutes");
  for (const op of ["resume", "restart", "backup_now"])
    assert.equal((await request(op)).reason, "busy");
  const handover = { op: "change_responsible", company: "lipa", phone: "+10000000002" };
  assert.equal((await controller.request(handover)).reason, "busy");
  assert.equal(fixture("checkpoints"), "3");
  fixture("search", links);
  assert.deepEqual(team("remove"), {});
  sudo("touch", home(a) + "/untouched");
  await attempt("damaged", "recovery_failed");
  assert.ok(present(home(a) + "/untouched"));
  for (const s of [a, b]) assert.ok(present(home(s) + "/original"));
  await attempt("moved");
  assert.ok(present(path + "/previous/service"));
  await attempt("empty");
  assert.ok(!present(home(a) + "/original"));
  sudo("touch", home(a) + "/partial");
  await attempt("return", "update_failed");
  original();
  const started = (name) =>
    Number(system("show", "-p", "ActiveEnterTimestampMonotonic", "--value", name));
  assert.ok(started("1ma-person-net@" + a + ".service") < started("1ma-health.timer"));
  assert.ok(!present(home(a) + "/partial"));
  assert.deepEqual(quota(), beforeQuota);
  system("start", "1ma-people-sweep");
  assert.equal(system("show", "-p", "MainPID", "--value", unit(b)), "0");
  assert.equal(fixture("checkpoints"), "0");
  const { telegram } = vm;
  const due = new Date(Math.ceil((Date.now() + 60000) / 60000) * 60000);
  const schedule = `
    const bots = (verb,input) => call("1ma-bots","bots.v2."+verb,input);
    const execution = {providerId:"acp-opencode",model:"acp-default",reasoningLevel:"medium"};
    const {botId} = await bots("importPackage",{package:"team-assistant",
      newChat:{projectId,execution,permissionMode:"accept-edits",workplace:"folder"}});
    const pkg = await bots("exportPackage",{botId});
    pkg.version++;
    pkg.routines.push({key:"due",name:"Due",message:"How many minutes in two hours?",
      cron:"${due.getUTCMinutes()} ${due.getUTCHours()} * * *",timezone:"UTC"});
    await bots("importPackage",{package:pkg});
    const routineId = (await bots("routines",{botId})).routines[0].id;
    await bots("setRoutineEnabled",{routineId,enabled:true});
    console.log(routineId);`;
  const routine = inside(a, schedule);
  const startAt = telegram.sent().length;
  const lost = attempt("commit", "unavailable");
  await until("stopped", () => present("/run/paused"));
  assert.ok(Date.now() < due.getTime());
  telegram.sendIn(
    { id: -555, type: "group", title: "Team" },
    { id: 5006, is_bot: false, first_name: "Staff", language_code: "en" },
    "@" + BOT_USER.username + " How many minutes in two hours?",
  );
  await sleep(due.getTime() - Date.now());
  sudo("touch", "/run/due");
  await lost;
  assert.ok(controller.get("lipa").changing);
  await polling();
  assert.equal((await request("update")).result, "updated");
  assert.equal((await request("status")).lastChange.result, "updated");
  assert.equal((await request("update")).result, "skipped");
  everybodyRunsFrom("/opt/company/releases/" + controller.desired.serviceDigest);
  assert.equal(fixture("checkpoints"), "1");
  const replies = () =>
    telegram
      .sent()
      .slice(startAt)
      .filter(({ params }) => params.chat_id === -555 && params.text?.includes("120 minutes"));
  await until("Telegram", () => replies().length > 0);
  const history = `
    const {runs} = await call("1ma-bots","bots.v2.routine",{routineId:"${routine}"});
    console.log(runs.map(r=>r.status).join(","));`;
  await until("routine", () => inside(a, history) === "succeeded");
  assert.equal(replies().length, 1);
  fixture("trials-back", b);
  // Only the first bundle has the timer that the backup drill needs.
  Object.assign(controller.desired, controller.get("lipa").previous);
  assert.equal((await request("update")).result, "updated");
  await polling();
  const { invite } = team("link");
  assert.ok(invite);
  appendFileSync(links, invite + "\n");
  writeFileSync(process.env.RUNNER_TEMP + "/employee", invite);
}
