#!/bin/bash
set -euo pipefail
artifact="$RUNNER_TEMP/company"
root="$TMPDIR"
digest=$(sha256sum "$artifact/company.tgz" | cut -d' ' -f1)
worker=$(jq -er .opencodeSha256 "$artifact/manifest.json")
# Exercise the release installer against the PR ref without relaxing its main-only CLI.
installer=cloud/bundle/install.sh
ref=$GITHUB_REF
revision=$GITHUB_SHA
run_install() {
  bash -c 'source "$1"; shift; install_bundle "$@"' installer "$installer" \
    "$ref" "$1" "$artifact" "$root/$2" "$revision" "$3"
}
mv "$artifact/attestation.json" "$root/signature"
if run_install service unsigned "$digest"; then exit 1; fi
test ! -e "$root/unsigned"
mv "$root/signature" "$artifact/attestation.json"
cp "$artifact/manifest.json" "$root/original"
echo ' ' >> "$artifact/manifest.json"
if run_install service mismatch "$digest"; then exit 1; fi
test ! -e "$root/mismatch"
mv "$root/original" "$artifact/manifest.json"
printf '\x00' | dd of="$artifact/company.tgz" bs=1 count=1 conv=notrunc
if run_install service tampered "$digest"; then exit 1; fi
test ! -e "$root/tampered"
printf '\x1f' | dd of="$artifact/company.tgz" bs=1 count=1 conv=notrunc
# The signature names this repository, this workflow, the ref and the revision.
refuse_signature() {
  if run_install service "$1" "$digest" 2>&1 | tee "$root/refusal"; then exit 1; fi
  test ! -e "$root/$1"
  grep -q "$2" "$root/refusal"
}
ref=refs/heads/other refuse_signature other-ref "expected SourceRepositoryRef to be"
revision=$(printf '0%.0s' {1..40}) refuse_signature other-revision "expected SourceRepositoryDigest to be"
sed 's/1ma-business/1ma/g' cloud/bundle/install.sh > "$root/other-repository.sh"
installer=$root/other-repository.sh refuse_signature other-repository 'verifying with issuer "sigstore.dev"'
sed 's/ci\.yml/superagent-e2e.yml/' cloud/bundle/install.sh > "$root/other-workflow.sh"
if cmp -s cloud/bundle/install.sh "$root/other-workflow.sh"; then exit 1; fi
installer=$root/other-workflow.sh refuse_signature other-workflow 'verifying with issuer "sigstore.dev"'
run_install service release "$digest"
run_install worker worker "$worker"
export XDG_CONFIG_HOME="$root/worker/config"
version=$(NO_COLOR=1 "$root/worker/opencode" --version)
echo "Worker version: $version"
test "$version" = "opencode v$(jq -er .opencode "$artifact/manifest.json")"
jq -e '.update=="disable" and .share=="disabled"' "$XDG_CONFIG_HOME/opencode/opencode.json"
# No network except loopback. Run both starts and the fake services without privileges.
sudo unshare --net -- bash -c '
  set -eu
  ip link set lo up
  exec setpriv --reuid="$1" --regid="$2" --clear-groups --no-new-privs \
    env -i HOME="$3" PATH=/usr/bin:/bin "$3/release/bin/node" cloud/bundle/smoke.mjs "$3/release" "$3/home"
' smoke "$(id -u)" "$(id -g)" "$root"

if [[ -f cloud/worker/provider.json ]]; then
  sudo apt-get update -qq
  sudo apt-get install -y nftables bubblewrap socat python3-seccomp
  sudo useradd --system --create-home cloud-service
  sudo "$root/release/cloud/worker/install" cloud-service "$root/worker/opencode"
  sudo -Hu cloud-service test ! -x /opt/1ma-worker/opencode
  sudo install -m 0644 cloud/bundle/worker.mjs /opt/worker-smoke.mjs
  sudo -Hu cloud-service "$(command -v node)" /opt/worker-smoke.mjs
  sudo bash cloud/setup/test/smoke.sh actions "$root/release"
else
  echo '::notice::Real OpenCode startup requires the worker package from PR 171'
fi
