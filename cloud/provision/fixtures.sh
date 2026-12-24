#!/bin/bash
set -euo pipefail
test "$GITHUB_ACTIONS" = true
# Local TLS, Telegram and model for the disposable Actions VM.
# One certificate serves the model and is the authority of the company's own names.
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj '/CN=setup.example' \
 -addext 'subjectAltName=IP:127.0.0.1' \
 -keyout "$TMPDIR/model-key.pem" -out "$TMPDIR/cert.pem" 2>/dev/null
sudo install -m 644 "$TMPDIR/cert.pem" /opt/cert.pem
sudo install -m 644 "$TMPDIR/model-key.pem" /opt/test-key.pem
sudo install -d /run/systemd/system/{1ma-proxy,company,1ma-setup,1ma-web}.service.d
sudo tee /opt/test-api.mjs >/dev/null <<'JS'
import { channel } from "node:diagnostics_channel";
channel("http.server.response.finish").subscribe(({request, response}) => {
  if (request.url === "/v1/chat/completions")
    console.log("Model response", response.statusCode);
});
const original = globalThis.fetch;
globalThis.fetch = (url, options) => {
  const local = url.replace("https://api.telegram.org/", "http://127.0.0.1:18431/");
  if (!/^https?:\/\/127\.0\.0\.1:1844?\d+\//.test(local)) throw Error("Unexpected address");
  return original(local, options);
};
JS
sudo tee /run/systemd/system/1ma-proxy.service.d/test.conf >/dev/null <<'UNIT'
[Service]
Environment=NODE_EXTRA_CA_CERTS=/opt/cert.pem
Environment=NODE_OPTIONS=--import=/opt/test-api.mjs
UNIT
sudo tee /run/systemd/system/company.service.d/test.conf >/dev/null <<'UNIT'
[Service]
Environment=E2E_TELEGRAM_API_BASE=http://127.0.0.1:18431
UNIT
# The runner's own proxy can hold port 443 of another loopback address, so listen
# only on the one the test uses. A failed start says why in the unit's journal.
sed -e '/^ tls {/,/^ }/c\ bind 127.0.0.1\n tls /opt/cert.pem /opt/test-key.pem' \
 -e '/^ log default {/,/^ }/d' cloud/setup/Caddyfile | sudo tee /opt/Caddyfile >/dev/null
sudo tee /run/systemd/system/1ma-setup.service.d/test.conf >/dev/null <<'UNIT'
[Service]
ExecStart=
ExecStart=/opt/1ma-model/setup/caddy run --config /opt/Caddyfile
StandardError=journal
UNIT
# The entrance's own file, with that authority and only the address the test uses.
sudo tee /opt/test-caddy >/dev/null <<'SH'
#!/bin/bash
set -euo pipefail
sed '/^ cert_issuer acme {/,/^ }/c\
 cert_issuer internal\
 skip_install_trust\
 default_bind 127.0.0.1\
 pki {\
  ca local {\
   root {\
    cert /opt/cert.pem\
    key /opt/test-key.pem\
   }\
  }\
 }' /etc/1ma-web/Caddyfile >"$RUNTIME_DIRECTORY/Caddyfile"
exec /opt/company/service/cloud/web/caddy "$1" --config "$RUNTIME_DIRECTORY/Caddyfile" --adapter caddyfile
SH
sudo chmod 755 /opt/test-caddy
sudo tee /run/systemd/system/1ma-web.service.d/test.conf >/dev/null <<'UNIT'
[Service]
ExecStart=
ExecStart=/opt/test-caddy run
ExecReload=
ExecReload=/opt/test-caddy reload
UNIT
