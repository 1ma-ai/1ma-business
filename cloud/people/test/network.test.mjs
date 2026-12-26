import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

// In namespaces of its own, so nothing of the machine is touched. A hosted runner lets
// only root make them.
const own = process.env.GITHUB_ACTIONS ? ["sudo", "unshare", "-nm"] : ["unshare", "-Urnm"];
const prepare = `
set -euo pipefail
network=$1
mount -t tmpfs none /run
mount -t tmpfs none /opt
mkdir -p /run/netns /run/bin /opt/company/service/bin
printf '#!/bin/sh\\necho 70\\n' >/opt/company/service/bin/node
printf '#!/bin/sh\\n' >/run/bin/nft
chmod +x /opt/company/service/bin/node /run/bin/nft
PATH=/run/bin:/usr/sbin:/usr/bin
`;

function run(script) {
  const [command, ...args] = own;
  const network = fileURLToPath(new URL("../network", import.meta.url));
  const done = spawnSync(command, [...args, "bash", "-c", prepare + script, "test", network], {
    encoding: "utf8",
    timeout: 30_000,
  });
  assert.equal(done.status, 0, done.stderr);
  return done.stdout.trim().split("\n");
}

const options = { skip: process.platform !== "linux" };

test("a network starts again while a process is still in the one before", options, () => {
  const said = run(`
"$network" up ann
ip netns exec 1ma-ann sleep 20 &
until [ "$(ip netns pids 1ma-ann)" ]; do sleep 0.01; done
"$network" up ann
kill -0 $!
kill $!
ip -br addr show 1mp70 | awk '{print $3}'
ip -n 1ma-ann route show default
`);
  assert.equal(said[0], "10.213.1.25/30");
  assert.match(said[1], /^default via 10\.213\.1\.25 dev eth0/);
});

test(
  "a network that is taken down leaves nothing, also when it was never finished",
  options,
  () => {
    const said = run(`
"$network" up ann
"$network" down ann
ip netns add 1ma-ann
"$network" down ann
"$network" down ann
echo "left: $(ip netns list)$(ip -o link show type veth)"
`);
    assert.deepEqual(said, ["left:"]);
  },
);

test("a program that asks for the server before it listens does not take its port", options, () => {
  const said = run(`
"$network" up ann
for port in 38886 38896; do
  ip netns exec 1ma-ann bash -c '
    echo "$0 $0" >/proc/sys/net/ipv4/ip_local_port_range
    if (exec 3<>/dev/tcp/127.0.0.1/$0) 2>/dev/null; then echo "taken: $0"; fi
  ' $port
done
echo done
`);
  assert.deepEqual(said, ["done"]);
});
