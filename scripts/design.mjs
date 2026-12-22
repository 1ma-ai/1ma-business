import { fileURLToPath } from "node:url";
import { checkPluginsDesign } from "../core/desktop/scripts/design-inventory.mjs";

checkPluginsDesign(fileURLToPath(new URL("..", import.meta.url)), {
  lockPath: fileURLToPath(new URL("../design/plugins.json", import.meta.url)),
  update: true,
});
console.log("wrote design/plugins.json; review its diff before committing");
