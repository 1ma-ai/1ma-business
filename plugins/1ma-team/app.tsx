import { definePluginApp } from "@get-bb/plugin-sdk/app";
import { FilesPage } from "./src/list.js";
import { PANEL, PathLine, Toolbar } from "./src/toolbar.js";
import { strings } from "./strings.js";

export default definePluginApp((app) => {
  app.slots.navPanel({
    id: "files",
    title: strings.title,
    icon: "Folder",
    path: PANEL,
    component: FilesPage,
    experimental_headerTitle: PathLine,
    headerContent: Toolbar,
  });
});
