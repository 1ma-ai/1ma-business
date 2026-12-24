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

// Each tag here shows one look: what it is given stands in it as it is.
const Working = () => <ActivityMotion motion="spin" icon="Spinner" aria-hidden />;
const Small = () => (
  <Button variant="outline" size="sm">
    Text
  </Button>
);
const Question = ({ children }: { children: ReactNode }) => (
  <Dialog open>
    <DialogContent hideCloseButton>
      <DialogHeader>
        <DialogTitle>Title</DialogTitle>
        <DialogDescription>Description</DialogDescription>
      </DialogHeader>
      <DialogFooter>{children}</DialogFooter>
    </DialogContent>
  </Dialog>
);

const samples: Record<string, ReactNode> = {
  Button: <Button>Text</Button>,
  "Button, disabled": <Button disabled>Text</Button>,
  "Button, working": (
    <Button disabled>
      <Working />
      Text
    </Button>
  ),
  "Button, outline": <Button variant="outline">Text</Button>,
  "Button, outline, disabled": (
    <Button variant="outline" disabled>
      Text
    </Button>
  ),
  "Button, outline, large": (
    <Button variant="outline" size="lg">
      Text
    </Button>
  ),
  "Button, outline, large, disabled": (
    <Button variant="outline" size="lg" disabled>
      Text
    </Button>
  ),
  "Button, small": <Small />,
  "Button, small, disabled": (
    <Button variant="outline" size="sm" disabled>
      Text
    </Button>
  ),
  "Button, small, working": (
    <Button variant="outline" size="sm" disabled>
      <Working />
      Text
    </Button>
  ),
  "Button, large": <Button size="lg">Text</Button>,
  "Button, large, disabled": (
    <Button size="lg" disabled>
      Text
    </Button>
  ),
  "Button, large, working": (
    <Button size="lg" disabled>
      <Working />
      Text
    </Button>
  ),
  "Button, as wide as the card": (
    <Button size="lg" className="w-full">
      Text
    </Button>
  ),
  "Button, as wide as the card, disabled": (
    <Button size="lg" className="w-full" disabled>
      Text
    </Button>
  ),
  "Button, as wide as the card, working": (
    <Button size="lg" className="w-full" disabled>
      <Working />
      Text
    </Button>
  ),
  "Button, destructive": <Button variant="destructive">Text</Button>,
  "Button, destructive, disabled": (
    <Button variant="destructive" disabled>
      Text
    </Button>
  ),
  "Button, destructive, working": (
    <Button variant="destructive" disabled>
      <Working />
      Text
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
      <SettingsListItem title="Title" control={<Small />} />
      <SettingsListItem
        title={<span>Title</span>}
        description="Description"
        control={
          <>
            <Small />
            <Small />
          </>
        }
      />
      <SettingsListItem title="Title" error="Error" control={<Small />} />
      <SettingsListItem title="Title" description="Description" error="Error" control={<Small />} />
    </SettingsList>
  ),
  "SettingsList, one row": (
    <SettingsList>
      <SettingsListItem title="Title" description="Description" control={<Small />} />
    </SettingsList>
  ),
  CardTitle: <CardTitle role="heading">Text</CardTitle>,
  CardDescription: <CardDescription>Text</CardDescription>,
  ActivityMotion: <Working />,
  Dialog: (
    <Question>
      <Button variant="outline">Cancel</Button>
      <Button>Text</Button>
    </Question>
  ),
  "Dialog, working": (
    <Question>
      <Button variant="outline" disabled>
        Cancel
      </Button>
      <Button disabled>
        <Working />
        Text
      </Button>
    </Question>
  ),
  "Dialog, destructive": (
    <Question>
      <Button variant="outline">Cancel</Button>
      <Button variant="destructive">Text</Button>
    </Question>
  ),
  "Dialog, destructive, working": (
    <Question>
      <Button variant="outline" disabled>
        Cancel
      </Button>
      <Button variant="destructive" disabled>
        <Working />
        Text
      </Button>
    </Question>
  ),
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
