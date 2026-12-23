// Every ready part of the pages, in every variant and state the pages use. The same script
// draws them inside the running app and under the pages' own style (compare.mjs).
import type { ReactNode } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import { ActivityMotion } from "../parts/components/ui/activity-motion";
import { Button } from "../parts/components/ui/button";
import { CardDescription, CardTitle } from "../parts/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "../parts/components/ui/dialog";
import { Input } from "../parts/components/ui/input";
import { SettingsList, SettingsListItem } from "../parts/components/ui/settings-section";

const spinner = <ActivityMotion motion="spin" icon="Spinner" aria-hidden />;
const small = (text: string) => (
  <Button variant="outline" size="sm">
    {text}
  </Button>
);
function question(text: string, destructive: boolean, busy: boolean) {
  return (
    <Dialog open>
      <DialogContent hideCloseButton>
        <DialogHeader>
          <DialogTitle>Title</DialogTitle>
          <DialogDescription>Description</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" disabled={busy}>
            Cancel
          </Button>
          <Button variant={destructive ? "destructive" : "default"} disabled={busy}>
            {busy && spinner}
            {text}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

const samples: Record<string, ReactNode> = {
  Button: <Button>Text</Button>,
  "Button, disabled": <Button disabled>Text</Button>,
  "Button, working": <Button disabled>{spinner}Text</Button>,
  "Button, outline": <Button variant="outline">Text</Button>,
  "Button, outline, disabled": (
    <Button variant="outline" disabled>
      Text
    </Button>
  ),
  "Button, small": small("Text"),
  "Button, small, disabled": (
    <Button variant="outline" size="sm" disabled>
      Text
    </Button>
  ),
  "Button, small, working": (
    <Button variant="outline" size="sm" disabled>
      {spinner}Text
    </Button>
  ),
  "Button, large": (
    <Button size="lg" className="w-full">
      Text
    </Button>
  ),
  "Button, large, working": (
    <Button size="lg" className="w-full" disabled>
      {spinner}Text
    </Button>
  ),
  "Button, destructive": <Button variant="destructive">Text</Button>,
  "Button, destructive, working": (
    <Button variant="destructive" disabled>
      {spinner}Text
    </Button>
  ),
  "Input, empty": <Input placeholder="Placeholder" />,
  "Input, filled": <Input defaultValue="Text" />,
  "Input, disabled": <Input placeholder="Placeholder" disabled />,
  "Input, password": <Input type="password" placeholder="Placeholder" />,
  "Input, password, filled": <Input type="password" defaultValue="Text" />,
  "Input, password, disabled": <Input type="password" defaultValue="Text" disabled />,
  "Input, read only": <Input readOnly defaultValue="Text" />,
  SettingsList: (
    <SettingsList>
      <SettingsListItem title="Title" control={small("Text")} />
      <SettingsListItem
        title={<span>Title</span>}
        description="Description"
        control={
          <>
            {small("Text")}
            {small("Text")}
          </>
        }
      />
      <SettingsListItem title="Title" error="Error" control={small("Text")} />
      <SettingsListItem
        title="Title"
        description="Description"
        error="Error"
        control={small("Text")}
      />
    </SettingsList>
  ),
  "SettingsList, one row": (
    <SettingsList>
      <SettingsListItem title="Title" description="Description" control={small("Text")} />
    </SettingsList>
  ),
  CardTitle: <CardTitle>Text</CardTitle>,
  CardDescription: <CardDescription>Text</CardDescription>,
  ActivityMotion: spinner,
  Dialog: question("Text", false, false),
  "Dialog, working": question("Text", false, true),
  "Dialog, destructive": question("Text", true, false),
  "Dialog, destructive, working": question("Text", true, true),
  "Dialog, a field": (
    <Dialog open>
      <DialogContent hideCloseButton>
        <DialogHeader>
          <DialogTitle>Title</DialogTitle>
          <DialogDescription>Description</DialogDescription>
        </DialogHeader>
        <Input readOnly defaultValue="Text" />
        <DialogFooter>
          <Button variant="outline">Done</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  ),
};

let root: ReturnType<typeof createRoot> | undefined;
// Draws one sample over the whole window and returns what it added to the page.
function draw(name: string) {
  root?.unmount();
  document.querySelector("[data-samples]")?.remove();
  const before = new Set(document.body.children);
  const box = document.createElement("div");
  box.dataset.samples = "";
  // A dialog of the app stands at 50.
  Object.assign(box.style, { position: "fixed", inset: "0", padding: "32px", zIndex: "49" });
  document.body.append(box);
  root = createRoot(box);
  flushSync(() => root!.render(samples[name]));
  return [...document.body.children].filter((one) => !before.has(one));
}
Object.assign(window, { samples: { names: Object.keys(samples), draw } });
