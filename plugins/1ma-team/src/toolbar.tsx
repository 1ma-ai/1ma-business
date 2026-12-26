import { Fragment, useEffect, useRef, useState, type FormEvent } from "react";
import { useBbNavigate, useRpc, type PluginNavPanelProps } from "@get-bb/plugin-sdk/app";
import { toast } from "sonner";
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbSeparator,
} from "../components/ui/breadcrumb.js";
import { Button } from "../components/ui/button.js";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "../components/ui/dialog.js";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "../components/ui/dropdown-menu.js";
import { COARSE_POINTER_COMPACT_ROW_HEIGHT_CLASS } from "../components/ui/coarse-pointer-sizing.js";
import { useIsCompactViewport } from "../components/ui/hooks/use-compact-viewport.js";
import { usePointerCoarse } from "../components/ui/hooks/use-pointer-coarse.js";
import { Input } from "../components/ui/input.js";
import { ResourceDetailCollection } from "../components/ui/resource/detail-shell.js";
import { SettingsListItem, SettingsListRows } from "../components/ui/settings-section.js";
import { cn } from "../lib/utils.js";
import { refusal, strings } from "../strings.js";
import { changed } from "./changes.js";
import type { Checked, filesRpc, Row } from "./contract.js";
import { day, folderOf, join, placeFrom, TRASH } from "./format.js";
import { operation } from "./limits.js";
import { upload, type Conflict, type NotAdded, type Picked } from "./upload.js";

export const PANEL = "files";
export const FILE_URL = "/api/v1/plugins/1ma-team/http/file";

/** The path line in bb's title bar. */
export function PathLine({ subPath }: PluginNavPanelProps) {
  const navigate = useBbNavigate();
  const parts = folderOf(subPath).split("/").filter(Boolean);
  if (parts[0] === TRASH) parts[0] = strings.trash;
  const steps = [strings.title, ...parts];
  return (
    <Breadcrumb className="min-w-0">
      <BreadcrumbList className="flex-nowrap sm:gap-1.5">
        {steps.map((name, index) =>
          index === parts.length ? (
            <BreadcrumbItem key={index} className="min-w-0">
              <h1 className="truncate font-semibold text-foreground">{name}</h1>
            </BreadcrumbItem>
          ) : (
            <Fragment key={index}>
              <BreadcrumbItem className="min-w-0">
                <BreadcrumbLink
                  asChild
                  className={cn(
                    "cursor-pointer truncate rounded-sm font-semibold focus-visible:ring-1 focus-visible:ring-ring focus-visible:outline-none",
                    COARSE_POINTER_COMPACT_ROW_HEIGHT_CLASS,
                  )}
                >
                  <button
                    type="button"
                    onClick={() =>
                      navigate.toPluginPanel(PANEL, { subPath: parts.slice(0, index).join("/") })
                    }
                  >
                    {name}
                  </button>
                </BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator>/</BreadcrumbSeparator>
            </Fragment>
          ),
        )}
      </BreadcrumbList>
    </Breadcrumb>
  );
}

/** In bb's title bar, or on a narrow screen in the page: the path needs the whole bar there. */
export function Toolbar({ subPath }: PluginNavPanelProps) {
  return useIsCompactViewport() ? null : <Buttons folder={folderOf(subPath)} />;
}

/** New folder and Upload. */
export function Buttons({ folder }: { folder: string }) {
  const navigate = useBbNavigate();
  const [opening, setOpening] = useState("");
  if (folder === TRASH) return null;
  const trash = () => navigate.toPluginPanel(PANEL, { subPath: TRASH });
  return (
    <div className="flex flex-wrap items-center gap-2">
      {!folder && (
        <Button size="sm" variant="outline" onClick={trash}>
          {strings.trash}
        </Button>
      )}
      <NameDialog key={opening} folder={folder} close={() => setOpening(operation())} />
      <Upload folder={folder} />
    </div>
  );
}

export function useWrite(close: () => void) {
  const here = useRef(true);
  useEffect(() => {
    here.current = true;
    return () => void (here.current = false);
  }, []);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  function finish(code?: string, success?: string) {
    setBusy(false);
    if (!code && success) toast.success(success);
    if (code && !here.current) toast.error(refusal(code));
    if (code && code !== "missing") return setProblem(refusal(code));
    if (here.current) close();
    changed();
  }
  return { busy, setBusy, problem, setProblem, finish, here };
}

export function NameDialog(props: { folder: string; row?: Row; close(): void }) {
  const { folder, row, close } = props;
  const original = row?.name ?? "";
  const select = useRef(!!row);
  const [open, setOpen] = useState(!!row);
  const rpc = useRpc<typeof filesRpc>();
  const [name, setName] = useState(original);
  const { busy, setBusy, problem, setProblem, finish } = useWrite(close);
  const create = async (event: FormEvent) => {
    event.preventDefault();
    const wanted = name.trim();
    if (!wanted || busy) return;
    setBusy(true);
    // A "/" would make two folders of one name.
    if (wanted.includes("/")) return finish("name");
    const path = join(folder, wanted);
    const call = original
      ? rpc.call("move", { path: join(folder, original), to: path })
      : rpc.call("createFolder", { path });
    finish((await call.catch(() => ({ code: "unavailable" }))).code);
  };

  return (
    <>
      {!row && (
        <Button type="button" variant="outline" size="sm" onClick={() => setOpen(true)}>
          {strings.newFolder}
        </Button>
      )}
      <Dialog open={open} onOpenChange={close}>
        <DialogContent className="sm:max-w-sm" aria-describedby={undefined}>
          <form className="grid gap-4" onSubmit={create}>
            <DialogHeader>
              <DialogTitle>{original ? strings.rename : strings.newFolder}</DialogTitle>
            </DialogHeader>
            <div className="space-y-2">
              <Input
                autoFocus
                onFocus={({ currentTarget }) => {
                  if (!select.current) return;
                  select.current = false;
                  const dot = row?.folder ? -1 : original.lastIndexOf(".");
                  // The dialog selects the whole input at the end of its focus handler.
                  const end = dot < 0 ? original.length : dot;
                  queueMicrotask(() => currentTarget.setSelectionRange(0, end));
                }}
                aria-label={strings.name}
                aria-invalid={problem !== null}
                placeholder={strings.name}
                value={name}
                onChange={(event) => {
                  setName(event.target.value);
                  setProblem(null);
                }}
              />
              {problem && (
                <p role="alert" className="text-xs text-destructive-text">
                  {problem}
                </p>
              )}
            </div>
            <DialogFooter>
              <Button type="button" variant="outline" disabled={busy} onClick={close}>
                {strings.cancel}
              </Button>
              <Button type="submit" disabled={busy}>
                {original ? strings.save : strings.create}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </>
  );
}

interface Question {
  files: Conflict[];
  answer(replace: boolean): void;
}

function Upload({ folder }: { folder: string }) {
  const rpc = useRpc<typeof filesRpc>();
  const phone = usePointerCoarse();
  const files = useRef<HTMLInputElement>(null);
  const folders = useRef<HTMLInputElement>(null);
  const here = useRef(true);
  const [progress, setProgress] = useState<string | null>(null);
  const [question, setQuestion] = useState<Question | null>(null);
  const [notAdded, setNotAdded] = useState<NotAdded[]>([]);

  useEffect(() => {
    here.current = true;
    return () => void (here.current = false);
  }, []);

  const start = async (input: HTMLInputElement) => {
    const picked: Picked[] = Array.from(input.files ?? [], (file) => ({
      path: join(folder, file.webkitRelativePath || file.name),
      file,
    }));
    input.value = "";
    if (!picked.length) return;
    const op = operation();
    setProgress(strings.upload);
    try {
      const result = await upload(picked, {
        async check(list) {
          const answer = await rpc.call("check", { files: list });
          if ("code" in answer) throw new Error(answer.code);
          return answer.files;
        },
        send: (file, from) => send(file, from, op),
        replace: (list) =>
          new Promise((resolve) => {
            // The person has left the page: nothing is replaced without their word.
            if (!here.current) {
              toast.error(strings.notAdded);
              return resolve(false);
            }
            const answer = (replace: boolean) => {
              setQuestion(null);
              resolve(replace);
            };
            setQuestion({ files: list, answer });
          }),
        progress: (now, all) => all > 1 && setProgress(strings.uploading(now, all)),
      });
      if (result.saved) toast.success(strings.uploaded);
      if (result.notAdded.length && here.current) setNotAdded(result.notAdded);
      else if (result.notAdded.length) toast.error(strings.notAdded);
    } catch {
      toast.error(refusal("unavailable"));
    }
    setProgress(null);
    changed();
  };

  const busy = progress !== null;
  const picker = (ref: typeof files, whole: boolean) => (
    <input
      ref={ref}
      type="file"
      multiple
      hidden
      aria-hidden
      data-picker={whole ? "folder" : "files"}
      {...(whole ? { webkitdirectory: "" } : {})}
      onChange={(event) => void start(event.currentTarget)}
    />
  );
  return (
    <>
      {picker(files, false)}
      {picker(folders, true)}
      {busy || phone ? (
        <Button type="button" size="sm" disabled={busy} onClick={() => files.current?.click()}>
          {progress ?? strings.upload}
        </Button>
      ) : (
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button type="button" size="sm">
              {strings.upload}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem onSelect={() => files.current?.click()}>
              {strings.uploadFiles}
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => folders.current?.click()}>
              {strings.uploadFolder}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      )}
      <Dialog open={question !== null} onOpenChange={(open) => open || question?.answer(false)}>
        <DialogContent
          className="sm:max-w-sm"
          {...(question?.files.length === 1 ? {} : { "aria-describedby": undefined })}
        >
          {question && <Replace {...question} folder={folder} />}
        </DialogContent>
      </Dialog>
      <Dialog open={notAdded.length > 0} onOpenChange={(open) => open || setNotAdded([])}>
        <DialogContent className="sm:max-w-sm" aria-describedby={undefined}>
          <DialogHeader>
            <DialogTitle>{strings.notAdded}</DialogTitle>
          </DialogHeader>
          <Names
            folder={folder}
            rows={notAdded.map(({ path, code }) => ({ path, about: refusal(code) }))}
          />
          <DialogFooter>
            <Button type="button" onClick={() => setNotAdded([])}>
              {strings.close}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function Replace({ files, answer, folder }: Question & { folder: string }) {
  const rows = files.map(({ path, saved }) => ({
    path,
    about: strings.savedBy(saved.who, day(saved.time)),
  }));
  const only = rows.length === 1 ? rows[0] : undefined;
  return (
    <>
      <DialogHeader>
        <DialogTitle className="leading-snug break-words">
          {only
            ? strings.replaceOne(placeFrom(folder, only.path))
            : strings.replaceMany(rows.length)}
        </DialogTitle>
        {only && <DialogDescription>{only.about}</DialogDescription>}
      </DialogHeader>
      {!only && <Names folder={folder} rows={rows} />}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={() => answer(false)}>
          {strings.cancel}
        </Button>
        <Button type="button" onClick={() => answer(true)}>
          {strings.replace}
        </Button>
      </DialogFooter>
    </>
  );
}

function Names({ folder, rows }: { folder: string; rows: { path: string; about: string }[] }) {
  return (
    <ResourceDetailCollection className="max-h-80 overflow-y-auto">
      <SettingsListRows>
        {rows.map(({ path, about }, index) => (
          <div key={index} className="px-3 py-2">
            <SettingsListItem title={placeFrom(folder, path)} description={about} />
          </div>
        ))}
      </SettingsListRows>
    </ResourceDetailCollection>
  );
}

export async function send(
  { path, file }: Picked,
  from: string | undefined,
  op: string,
): Promise<Checked> {
  const query = new URLSearchParams({ path, op, ...(from ? { from } : {}) });
  try {
    const answer = await fetch(`${FILE_URL}?${query}`, {
      method: "PUT",
      // Not JSON: bb takes nothing else from a signed-in page (README.md).
      headers: { "content-type": "application/json" },
      body: file,
    });
    const result = (await answer.json()) as Checked;
    if (answer.ok) return {};
    return result.code ? result : { code: "unavailable" };
  } catch {
    return { code: "unavailable" };
  }
}
