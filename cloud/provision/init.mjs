import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { gzipSync } from "node:zlib";
import { isIPv4 } from "node:net";

const read = (file) => readFileSync(new URL(file, import.meta.url), "utf8");
const write = (name, body, mode) =>
  `base64 -d <<< ${gzipSync(body).toString("base64")} | gzip -d > ${name}\nchmod ${mode} ${name}`;
// Every file of the first boot: its text, its name on the server and its mode.
const files = [
  ["../bundle/install.sh", "install.sh", 644],
  ["bootstrap", "bootstrap", 755],
  ["stage.sh", "stage.sh", 755],
  ["limits", "limits", 755],
  ["launcher", "launcher", 755],
  ["start", "start", 755],
  ["company.service", "/etc/systemd/system/company.service", 644],
  ["company.service", "company.service", 644],
  ["operations.mjs", "operations.mjs", 644],
  ["vm.mjs", "vm.mjs", 644],
].map(([source, ...place]) => [read(source), ...place]);
// A build carries the same digest. A server is ordered only when both are equal.
export const firstBoot = createHash("sha256")
  .update(JSON.stringify([read("init.mjs"), ...files.map(([text]) => text)]))
  .digest("hex");

export function cloudInit(
  { address, key, ghDigest },
  { generation, release, serviceDigest, workerDigest },
) {
  if (
    !isIPv4(address) ||
    !/^ssh-ed25519 [A-Za-z0-9+/]{68}$/.test(key) ||
    !/^[a-f0-9]{32}$/.test(generation) ||
    !/^[a-f0-9]{40}$/.test(release) ||
    ![ghDigest, serviceDigest, workerDigest].every((d) => /^[a-f0-9]{64}$/.test(d))
  )
    throw Error("Invalid provisioning inputs");
  const pins =
    "revision=" +
    release +
    "\nservice_digest=" +
    serviceDigest +
    "\nworker_digest=" +
    workerDigest +
    "\ngh_digest=" +
    ghDigest +
    "\n";
  return `#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get -o DPkg::Lock::Timeout=600 update -qq
apt-get -o DPkg::Lock::Timeout=600 install -y --no-install-recommends nftables openssh-server restic sudo curl ca-certificates openssl git iproute2 apparmor bubblewrap socat python3-seccomp unattended-upgrades poppler-utils python3-docx python3-openpyxl
cat >/etc/nftables.conf <<'NFT'
table inet company {
 chain input {
  type filter hook input priority filter; policy drop;
  iifname lo accept
  tcp dport 443 accept
  ct state established,related accept
  ip saddr ${address} tcp dport 22 accept
 }
}
NFT
systemctl enable nftables
systemctl restart nftables
useradd --system --user-group --home-dir /var/lib/1ma --no-create-home --shell /usr/sbin/nologin cloud-service
install -d -m 0700 -o cloud-service -g cloud-service /var/lib/1ma
useradd --system --user-group --home-dir /opt/company/stage --no-create-home --shell /usr/sbin/nologin cloud-stage
useradd --system --user-group --home-dir /var/lib/cloud-operator --no-create-home --shell /bin/sh cloud-operator
install -d -m 0755 /var/lib/cloud-operator/.ssh /opt/company
cd /opt/company
${write("pins", pins, 644)}
${files.map(([text, name, mode]) => write(name, text, mode)).join("\n")}
ln -s service/node_modules node_modules
echo 'cloud-operator ALL=(root) NOPASSWD: /opt/company/bootstrap "", /opt/company/release "", /opt/company/service/bin/node /opt/company/vm.mjs'  >/etc/sudoers.d/company
chmod 440 /etc/sudoers.d/company
visudo -cf /etc/sudoers.d/company
cat > /opt/company/operator <<'OP'
#!/bin/sh
case "$SSH_ORIGINAL_COMMAND" in
  register) echo '${generation}' ;;
  install) exec /usr/bin/sudo -n /opt/company/bootstrap ;;
  apply-${generation}) exec /usr/bin/sudo -n /opt/company/release ;;
  operate-${generation}) exec /usr/bin/sudo -n /opt/company/service/bin/node /opt/company/vm.mjs ;;
  forward-${generation})
    systemctl is-active --quiet company.service || exit 1
    test "$(curl -qs --max-time 3 -o /dev/null -w '%{http_code}' http://127.0.0.1:38886/api/v1/threads)" = 401 || exit 1
    exec timeout 300 socat STDIO TCP4:127.0.0.1:38886 ;;
  *) exit 64 ;;
esac
OP
chmod 755 /opt/company/operator
echo 'restrict,command="/opt/company/operator" ${key}' >/var/lib/cloud-operator/.ssh/authorized_keys
cat >/etc/ssh/sshd_config.d/00-company.conf <<'SSH'
PermitRootLogin no
AllowUsers cloud-operator
PasswordAuthentication no
KbdInteractiveAuthentication no
DisableForwarding yes
PermitTTY no
SSH
ssh-keygen -A
systemctl restart ssh
`;
}
