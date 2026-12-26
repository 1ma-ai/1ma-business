#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
server=$RUNNER_TEMP/server
out=$RUNNER_TEMP/company
root=$RUNNER_TEMP/payload
mkdir -p "$out" "$root/bin"
version=2.6.4
checksum=df2551f1e95cb7f2a2582643303693faf09d0cda16689d5f9f7b1ff380bdd170
archive=$RUNNER_TEMP/opencode.tar.gz
curl -fsSL "https://github.com/anomalyco/opencode/releases/download/v$version/opencode-linux-x64.tar.gz" -o "$archive"
echo "$checksum  $archive" | sha256sum -c -
tar -xzf "$archive" -O opencode > "$out/opencode"
chmod 755 "$out/opencode"
install -m755 "$(command -v node)" "$root/bin/"
cp manifest.mjs person.mjs policy.mjs provider.mjs service.mjs "$root/"
mkdir -p "$root/cloud/"{proxy,health,backup,provision,web}
cp ../provision/{units,release,release-check.mjs,vm.mjs,operations.mjs,stage.sh,start,launcher,limits,company.service} \
  install.sh "$root/cloud/provision/"
chmod 755 "$root/cloud/provision/"{units,release,start,launcher,limits}
cp -a ../backup/{backup,home,restore,askpass,install,paths.json,restore.conf,*.service,*.timer} "$root/cloud/backup/"
# Same Caddy build as core/plugins/1ma-gateway/src/binaries.ts.
caddy=$RUNNER_TEMP/caddy.tar.gz
curl -fsSL "https://github.com/caddyserver/caddy/releases/download/v2.11.9/caddy_2.11.9_linux_amd64.tar.gz" -o "$caddy"
echo "5b8cb7faf8726a2028ad96a66e54e6e81e8f361bc6175e5d22bbd997cc5177fb  $caddy" | sha256sum -c -
tar -xzf "$caddy" -O caddy > "$root/cloud/web/caddy"
echo "a563843e11cbce39c557bd429ebb787d56f49d51d9bbb3292cd9b36b37a60cdf  $root/cloud/web/caddy" | sha256sum -c -
chmod 755 "$root/cloud/web/caddy"
mkdir "$root/cloud/people"
cp ../people/{agent,install,limits,network,*.nft,*.socket,*.service,*.timer,*.mjs} "$root/cloud/people/"
cp ../web/{install,*.service,*.socket,*.mjs} "$root/cloud/web/"
mkdir "$root/cloud/web/pages"
cp -r ../web/pages/dist "$root/cloud/web/pages/"
# The service reads them all when it starts, or does not start.
node --input-type=module -e '
  const { load } = await import(process.argv[1] + "page.mjs");
  load(new URL(process.argv[1] + "pages/dist/"));' "file://$root/cloud/web/"
mkdir "$root/team"
cp ../team/{install,refused.json,*.py,*.socket,*.service} "$root/team/"
../team/papers "$root/reader"
# A person's 1ma builds this plugin where it runs and downloads nothing for it: its sources,
# its packages as the lockfile has them and, below, bb's four build tools.
git -C ../.. archive HEAD plugins/1ma-team | tar -xf - -C "$root"
pnpm --filter bb-plugin-1ma-team deploy --prod --ignore-scripts --config.inject-workspace-packages=true \
  --config.node-linker=hoisted "$RUNNER_TEMP/plugin"
# pnpm's notes about this machine, one of them closed to everybody else.
rm -r "$RUNNER_TEMP/plugin/node_modules/".{modules.yaml,pnpm,pnpm-workspace-state-v1.json}
mv "$RUNNER_TEMP/plugin/node_modules" "$root/plugins/1ma-team/"
cp ../health/{*.mjs,*.json,*.service,*.timer} "$root/cloud/health/"
cp ../proxy/{*.mjs,*.service,install} "$root/cloud/proxy/"
if [[ -f ../worker/provider.json ]]; then
  mkdir -p "$root/cloud/worker"
  cp ../worker/{install,refresh-bwrap,*.py,provider.json,proxy.json,1ma-worker.apparmor} "$root/cloud/worker/"
  chmod 755 "$root/cloud/worker/"{launcher,sandbox}.py
fi
echo '{"name":"company-server","private":true}' > "$root/package.json"
packages=("$server"/1ma-server-*.tgz)
test "${#packages[@]}" = 1
read -ra tools <<<"$PLUGIN_TOOLS"
npm install --prefix "$root" --no-audit --no-fund --omit=dev --no-save "${packages[0]}" "${tools[@]}"
node pack.mjs "$root" "$server/1ma-provenance.json" "${packages[0]}" "$version" "$checksum" "$out/opencode"
jq --argjson built "$(git show -s --format=%ct HEAD)" '.built = $built' "$root/manifest.json" > "$out/manifest.json"
cp "$out/manifest.json" "$root/"
tar -C "$root" -cf - . | gzip -1 > "$out/company.tgz"
(cd "$out" && sha256sum company.tgz)
