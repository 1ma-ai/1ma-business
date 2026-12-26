import { useEffect, useRef, useState } from "react";
import { useRpc } from "@get-bb/plugin-sdk/app";
import { Button } from "../components/ui/button.js";
import { Dialog, DialogTitle, DialogContent, DialogFooter } from "../components/ui/dialog.js";
import * as UI from "../components/ui/select.js";
import { SettingsListItem, SettingsListRows } from "../components/ui/settings-section.js";
import { strings } from "../strings.js";
import type { filesRpc, Row, Saved } from "./contract.js";
import { clock, day, join, parent, place } from "./format.js";
import { operation } from "./limits.js";
import { NameDialog, send, useWrite } from "./toolbar.js";

export type Edit = {
  kind: "versions" | "move" | "rename";
  row: Row;
  id: string;
  children: string[];
  folder: string;
  roots(): Promise<string[]>;
};
const ending = (name: string) => name.match(/\.[^.]*$/)?.[0].toLowerCase() ?? "";

export function Restore({ busy, onClick }: { busy?: boolean; onClick(): void }) {
  return (
    <Button variant="outline" size="sm" disabled={busy} onClick={onClick}>
      {strings.restore}
    </Button>
  );
}

export function FileDialog(props: Edit & { close(): void }) {
  const { folder, close, roots, kind, row, children } = props;
  const { name } = row;
  const path = join(folder, name);
  const move = kind === "move";
  const rpc = useRpc<typeof filesRpc>();
  const picker = useRef<HTMLInputElement>(null);
  const { busy, setBusy, problem, setProblem, finish, here } = useWrite(close);
  const [versions, setVersions] = useState<Saved[]>([]);
  const [from, setFrom] = useState(row.folder ? "" : row.version);
  const [places, setPlaces] = useState<string[]>([]);
  const [target, setTarget] = useState(folder ? "/" : children[0]!);
  async function load(conflict = false) {
    if (move) {
      const paths = new Set(folder ? ["/", ...(await roots())] : []);
      for (let p = parent(folder); p; p = parent(p)) paths.add(p);
      paths.delete(folder);
      setPlaces([...paths, ...children.map((child) => join(folder, child))]);
    } else if (kind === "versions") {
      const answer = await rpc.call("versions", { path });
      if ("code" in answer) return finish(answer.code);
      setVersions(answer.versions);
      const current = answer.versions[0]!;
      if (conflict) setProblem(strings.savedBy(current.who, day(current.time)));
      setBusy(false);
    }
  }
  const initial = useRef(() => load().catch(() => finish("unavailable")));
  useEffect(() => {
    void initial.current();
  }, []);
  if (kind === "rename") return <NameDialog folder={folder} row={row} close={close} />;
  async function save(value: string | File) {
    if (busy) return;
    setBusy(true);
    try {
      if (move) {
        const to = target === "/" ? "" : target;
        const result = await rpc.call("move", { path, to: join(to, name), from });
        if ("version" in result && here.current) {
          setFrom(result.version);
          setProblem(strings.savedBy(result.who, day(result.time)));
          return setBusy(false);
        }
        return finish(result.code, strings.moved(place(to)));
      }
      const current = versions[0]!.version;
      const file = typeof value !== "string";
      const result = file
        ? await send({ path, file: value }, current, operation())
        : await rpc.call("restore", { path, version: value, from: current });
      const code = "code" in result ? result.code : undefined;
      if (code === "exists" && here.current) return await load(true);
      finish(code, file ? strings.uploaded : strings.restored);
    } catch {
      finish("unavailable");
    }
  }
  const pending = busy || !(move ? places : versions).length;
  const pick = () => picker.current?.click();
  const width = move ? "sm:max-w-sm" : "sm:max-w-xl";
  return (
    <Dialog open onOpenChange={close}>
      <DialogContent className={width} aria-describedby={undefined} hideCloseButton>
        <DialogTitle className="break-words">{move ? strings.moveOne(name) : name}</DialogTitle>

        {move ? (
          <UI.Select value={target} onValueChange={setTarget} disabled={busy}>
            <UI.SelectTrigger aria-label={strings.uploadFolder}>
              <UI.SelectValue />
            </UI.SelectTrigger>
            <UI.SelectContent>
              {places.map((p) => (
                <UI.SelectItem key={p} value={p} className="[overflow-wrap:anywhere]">
                  {p === "/" ? strings.title : place(p)}
                </UI.SelectItem>
              ))}
            </UI.SelectContent>
          </UI.Select>
        ) : (
          <div className="max-h-80 overflow-y-auto">
            <SettingsListRows>
              {versions.map(({ version, time, who }, i) => (
                <SettingsListItem
                  key={version}
                  title={[who, day(time), clock(time)].filter(Boolean).join(", ")}
                  control={
                    i ? <Restore busy={busy} onClick={() => void save(version)} /> : strings.current
                  }
                />
              ))}
            </SettingsListRows>
          </div>
        )}
        {problem && (
          <p role="alert" className="text-xs text-destructive-text">
            {problem}
          </p>
        )}
        {!move && (
          <input
            type="file"
            hidden
            ref={picker}
            accept={ending(name)}
            onChange={(e) => {
              const file = e.target.files?.[0];
              e.target.value = "";
              if (file && ending(file.name) !== ending(name)) return finish("type");
              if (file) void save(file);
            }}
          />
        )}
        <DialogFooter>
          <Button variant="outline" disabled={move ? busy : pending} onClick={move ? close : pick}>
            {move ? strings.cancel : strings.uploadVersion}
          </Button>
          <Button disabled={move ? pending : busy} onClick={move ? () => void save(target) : close}>
            {move ? strings.move : strings.close}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
