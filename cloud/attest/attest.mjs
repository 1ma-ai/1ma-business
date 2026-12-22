// attest.mjs <bundle to write> <file>...
//
// actions/attest signs with GitHub's own service in a private repository and
// stores the result there, both only on Enterprise Cloud. This signs with the
// public Sigstore instead and keeps the bundle in a file, which
// `gh attestation verify --bundle` reads. The public log gets the names of the
// repository and the workflow, the commit and the digests, never the files.
import { createHash } from "node:crypto";
import { createReadStream, writeFileSync } from "node:fs";
import { basename } from "node:path";
import { attestProvenance } from "@actions/attest";

const [out, ...files] = process.argv.slice(2);
if (files.length === 0) throw new Error("usage: attest.mjs <bundle to write> <file>...");
const subjects = [];
for (const file of files) {
  const hash = createHash("sha256");
  for await (const chunk of createReadStream(file)) hash.update(chunk);
  subjects.push({ name: basename(file), digest: { sha256: hash.digest("hex") } });
}
const { bundle } = await attestProvenance({
  subjects,
  token: "",
  sigstore: "public-good",
  skipWrite: true,
});
writeFileSync(out, JSON.stringify(bundle) + "\n");
