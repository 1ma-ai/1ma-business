// The helper runs this as the person while their server is stopped. It deletes
// the local token and every plugin token bb would read, now or after rolling a
// plugin back. It goes to the paths bb uses and follows links on the way like bb
// does, so nothing else is touched. A token that is a link goes itself.
import { readdirSync, unlinkSync } from "node:fs";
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

const data = process.argv[2];
const plugins = join(data, "plugins");
const copies = join(plugins, "snapshots");
// bb's rule for a plugin's id, and the folders it keeps for itself beside them.
const own = ["cache", "npm", "runtime", "snapshots"];
const ids = (folder) =>
  list(folder).filter((name) => /^[a-z0-9][a-z0-9-]*$/.test(name) && !own.includes(name));

drop(join(data, "local-access-token"));
for (const id of ids(plugins)) drop(join(plugins, id, "secrets/.http-token"));
for (const id of ids(copies))
  for (const copy of list(join(copies, id))) drop(join(copies, id, copy, "secrets/.http-token"));
