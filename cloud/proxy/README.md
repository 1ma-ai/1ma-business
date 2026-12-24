# Company model service

One company VM, one OpenAI-compatible HTTPS chat-completions endpoint, one permitted model. Each worker sees only the alias `company`, a random VM credential, a loopback port and the token limits. An untrusted worker can spend up to the company limit. It cannot issue setup links or obtain the vendor credential. Root, the verified runtime, the configured model vendor and the authenticated Telegram client are trusted. Root access to the VM is equivalent to access to the key. Never expose a shell, a filesystem browser, process memory, raw backups or a generic command interface to an operator or agent.

## Provisioning contract

Use the verified, sealed company bundle on a fresh systemd VM after installing the worker. Install nftables. The bundle includes the same checksummed Caddy 2.11.9 executable as 1ma Gateway. Keep any distribution Caddy service disabled. Keep other listeners off the public interfaces. The controller creates a DNS A record with a fresh random 32-hex-character label under its setup zone, pointing to this VM. Pass the resulting single hostname as `host`. No DNS credential goes to the VM.

The VM firewall in `cloud/setup/company.nft` takes the controller's IPv4 address as `nft -D controller="$controller" -f cloud/setup/company.nft`. Install it persistently before startup. If provisioning supplies the surrounding default-deny chain, retain the exact `inet company setup_ports` timeout set and the two HTTPS rules before established connections in that chain. A separate upstream firewall must allow TCP 443 to reach this filter while a link is open. Do not expose HTTP, UDP 443 or any service port. Only the controller gets SSH.

Run `cloud/proxy/install` once as the provisioner from the release. Supply the following JSON structure on private stdin, substituting the controller's settings. Never use shell arguments, user data or a task for the bot token.

```json
{
  "host": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa.setup.example",
  "company": "Lipa",
  "bot": "42:fixture",
  "policy": {
    "provider": "Example",
    "endpoint": "https://model.example/v1/chat/completions",
    "model": "fixture",
    "context": 32768,
    "input": 100,
    "output": 300,
    "limit": 1000000000
  }
}
```

The installer creates two non-login users, installs a dedicated Node runtime and issues the worker file with group `1ma-channel` and mode 0640. The policy and bot token live in `/etc/1ma-proxy.json` (root and proxy only). The key lives separately in `/var/lib/1ma-proxy/vendor` (proxy only). Exclude these files and temporary writes from diagnostics. Stop work during upgrades. Preserve the private state directory and VM credential across restarts.

## Spend and reporting

Use integer nanodollars for the monthly limit, rates per token and costs. Require a vendor-enforced hard **combined** context bound, one completion per request, reliable prompt and completion counts including billed reasoning, flat per-token prices and no additional fees. Configure the full bound and maximum applicable rates. Do not admit a vendor until these assumptions have been verified. This is a text and function-calling adapter. The vendor must enforce `max_tokens` and return a chat completion stream with usage when asked for `stream_options.include_usage`. The gateway makes one such request for every chat and setup check. It sends filtered deltas to streaming clients under its own ID and the model alias `company`. For other clients it assembles one answer, joining tool calls by index. The gateway stops a reply if a piece contains the vendor key. It checks each piece separately. A broken stream never gets a successful `[DONE]` marker. No arbitrary routes, vendor headers, redirects, provider overrides or paid vendor tools.

The gateway accepts OpenRouter’s repeated finish on an empty usage trailer. A filtered reply with usage counts at the reported cost. Mistral thinking blocks appear as `reasoning_content` to clients. On requests to `api.mistral.ai` the gateway restores those blocks in assistant history. Other endpoints keep the client’s reasoning field.

OpenCode declares text-only model input so inline images stay out of requests, including on later turns. The proxy also replaces image and PDF parts in compatible chat requests with text notes before dispatch. Unsupported or malformed content parts still fail validation.

OpenCode receives the combined context window for automatic compaction. Both the worker and the proxy cap a reply at half the window or 8192 tokens, whichever is smaller. Verify that the vendor accepts this cap and that the window fits the initial system prompt, the configured tool schemas and a reply. OpenCode counts them before the first turn. The policy's `output` field is a price per token. The upstream deadline is 280 seconds, below the 290-second proxy socket timeout and OpenCode 2.6.4’s 300-second default header timeout.

One conditional SQLite insert reserves `C × i + min(C, M) × max(0, o − i)` before dispatch. Here C is the combined window, M the enforced answer cap on this request, i the input rate and o the output rate. This prices the entire window as input and adds the largest possible premium for output. The one-token key check uses the same rule. A request that does not fit gets no ledger row. A chat gets HTTP 429 with `retry-after: 1` if it would fit once the calls now running give back their reservations, and HTTP 402 otherwise. A key check always gets 402. Reservations left by an earlier process count as spent. Periods follow UTC dispatch time.

The `usage` table in `/var/lib/1ma-proxy/usage.db` contains ISO UTC `time`, `slug` (empty for bots and setup), configured `model`, `purpose` (setup/chat), `input` and `output` token counts, `cost` and `outcome`. Sum all costs for the amount counted against the limit.

| Outcome       | Meaning                                                                                    | Token counts  | Cost                                                                      |
| ------------- | ------------------------------------------------------------------------------------------ | ------------- | ------------------------------------------------------------------------- |
| `ok`          | Finished stream with usage, even if the client disconnected                                | Vendor counts | Actual cost. If the vendor exceeds either bound, at least the reservation |
| `key-refused` | Vendor returned 401 or 403                                                                 | Null          | Zero                                                                      |
| `refused`     | Failure to connect or other unbilled HTTP refusal                                          | Null          | Zero                                                                      |
| `unknown`     | HTTP 504 or 524, ambiguous timeout, lost stream, missing usage, invalid or oversized reply | Null          | Full reservation                                                          |
| `reserved`    | In progress or interrupted before reconciliation                                           | Null          | Full reservation                                                          |

The hard limit depends on the vendor honoring those bounds and leaving refused calls unbilled. OpenCode gets HTTP 424 for a missing or rejected key, 429 with a retry delay for throttling and for a request that only running calls leave no room for, 402 when the monthly limit is spent, and 503 for provider failures. Ambiguous failures and deterministic rejections set `x-should-retry: false`. After streaming starts, a failure ends the stream with numeric `error.code` 424 so OpenCode does not retry the charged call.

## Employee access

The model listener accepts only `POST /v1/chat/completions`. It checks the bot bearer credential or looks up `/run/1ma-model-people/<SHA-256 of the bearer key in lowercase hex>` before reading the body. The helper owns that directory and grants read access only to the gateway. Each file contains one slug. The helper removes the mapping on shutdown and recreates it at boot. The gateway keeps no credential cache.

Bots keep their 2 MiB body limit. Employees can send 16 MiB including attachments. The listener accepts 128 connections, with at most four pending requests per person and 24 across people. Bot requests have 32 independent slots. The 1536 MiB unit limit allows for 384 MiB of employee uploads and 64 MiB of bot uploads, plus parsing, outgoing requests, stream buffers and the runtime.

## Private key management

Root uses HTTP over `/run/1ma-proxy/admin.sock`. `GET /state` returns `{provider, connected, lastRefused, limitReached}`. The first two flags are about the saved key: `lastRefused` is its last definitive result in the ledger, where a refused check of another key does not count. `limitReached` is true when a chat without `max_tokens` would now get 402. `POST /check` takes `{"key":"…"}`, asks the vendor and returns an empty 204 if the key works, 422 if it has no valid form or the vendor refused it, 429 if the monthly limit prevented the check and 503 if the check failed for any other reason. It saves nothing. `POST /key` takes the same body and saves the key without a check, so its caller asks `/check` first and saves only if it may still do so. The controller sends a key only for the owner’s `1ma cloud ai-key <company>` operation. The people helper sends the one an administrator saves on the Team page. Never include a key in arguments or diagnostics.

## Enrollment

After contact enrollment WP9 calls `await issueKeyLink(telegramUserId, language)` from `cloud/setup/issue.mjs` as the trusted VM provisioner. Use the enrolled positive numeric user ID, never a group, username or a request parameter. Use `ru` or `en` from the conversation. The private socket accepts one active link. A retry while active fails. The only output is success or failure. The bot sends a private inline keyboard Mini App button after HTTPS readiness and a confirmation on save. A failed confirmation emits a fixed diagnostic and leaves the saved key in effect.

The gate socket activates a fixed root helper. It opens only TCP 443 for up to 30 minutes and stops Caddy on disconnect. The kernel timeout and service runtime limit bound a failed cleanup. There is no persistent public route. The setup path serves an inert shell until [Telegram init data](https://core.telegram.org/bots/webapps#validating-data-received-via-the-mini-app) verifies. The company and provider appear only then. A failed probe can be retried while the link is live. A successful save, expiry or proxy restart invalidates the link. Caddy uses [TLS-ALPN](https://caddyserver.com/docs/caddyfile/directives/tls), disables redirects and the admin endpoint and proxies only to the separate setup socket. No external scripts, access logs or browser storage.
