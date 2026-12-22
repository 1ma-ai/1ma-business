// The helper runs this as the person while their server is stopped. It deletes
// the local token and every plugin token bb would read, now or after rolling a
// plugin back, and touches nothing else. A token that is a link goes itself. A
// link in place of a folder refuses: it can lead bb to another place than us, and
// bb never makes one here.
import { lstatSync, readdirSync, unlinkSync } from "node:fs";
import { join } from "node:path";

// Where bb finds no file, there is no token. Any other error refuses the link.
function unless(codes, action) {
  try {
    return action();
  } catch (error) {
    if (!codes.includes(error.code)) throw error;
  }
}
const list = (folder) => unless(["ENOENT", "ENOTDIR"], () => readdirSync(folder)) ?? [];
const drop = (file) => unless(["ENOENT", "ENOTDIR", "EISDIR"], () => unlinkSync(file));
function real(folder) {
  if (unless(["ENOENT", "ENOTDIR"], () => lstatSync(folder))?.isSymbolicLink())
    throw new Error("A link in place of a folder");
  return folder;
}
const dropSecret = (owner) => drop(join(real(join(owner, "secrets")), ".http-token"));

const data = real(process.argv[2]);
const plugins = real(join(data, "plugins"));
const copies = real(join(plugins, "snapshots"));
// bb's rule for a plugin's id, and the folders it keeps for itself beside them.
const own = ["cache", "npm", "runtime", "snapshots"];
const ids = (folder) =>
  list(folder).filter((name) => /^[a-z0-9][a-z0-9-]*$/.test(name) && !own.includes(name));

drop(join(data, "local-access-token"));
for (const id of ids(plugins)) dropSecret(real(join(plugins, id)));
for (const id of ids(copies))
  for (const copy of list(real(join(copies, id)))) dropSecret(real(join(copies, id, copy)));
