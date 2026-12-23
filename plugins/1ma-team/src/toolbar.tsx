import { useEffect, useRef, useState, type FormEvent } from "react";
import { useBbNavigate, useRpc, type PluginNavPanelProps } from "@get-bb/plugin-sdk/app";
import { toast } from "sonner";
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
import { cn } from "../lib/utils.js";
import { refusal, strings } from "../strings.js";
import { changed } from "./changes.js";
import type { Checked, filesRpc } from "./contract.js";
import { day, folderOf, join, placeFrom } from "./format.js";
import { operation } from "./limits.js";
import { upload, type Conflict, type NotAdded, type Picked } from "./upload.js";

export const PANEL = "files";
export const FILE_URL = "/api/v1/plugins/1ma-team/http/file";

/** The path line in bb's title bar. */
export function PathLine({ subPath }: PluginNavPanelProps) {
  const navigate = useBbNavigate();
  const parts = folderOf(subPath).split("/").filter(Boolean);
  const steps = [strings.title, ...parts];
  return (
    <nav className="flex min-w-0 items-center gap-1.5 text-sm">
      {steps.map((name, index) =>
        index === parts.length ? (
          <h1 key={index} className="min-w-0 truncate font-semibold">
            {name}
          </h1>
        ) : (
          <span key={index} className="flex min-w-0 shrink items-center gap-1.5">
            <button
              type="button"
              className={cn(
                "min-w-0 cursor-pointer truncate rounded-sm font-semibold text-muted-foreground hover:text-foreground focus-visible:ring-1 focus-visible:ring-ring focus-visible:outline-none",
                COARSE_POINTER_COMPACT_ROW_HEIGHT_CLASS,
              )}
              onClick={() =>
                navigate.toPluginPanel(PANEL, { subPath: parts.slice(0, index).join("/") })
              }
            >
              {name}
            </button>
            <span className="text-muted-foreground">/</span>
          </span>
        ),
      )}
    </nav>
  );
}

/** In bb's title bar, or on a narrow screen in the page: the path needs the whole bar there. */
export function Toolbar({ subPath }: PluginNavPanelProps) {
  return useIsCompactViewport() ? null : <Buttons folder={folderOf(subPath)} />;
}

/** New folder and Upload. */
export function Buttons({ folder }: { folder: string }) {
  return (
    <div className="flex items-center gap-2">
      <NewFolder folder={folder} />
      <Upload folder={folder} />
    </div>
  );
}

function NewFolder({ folder }: { folder: string }) {
  const rpc = useRpc<typeof filesRpc>();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const show = (next: boolean) => {
    setOpen(next);
    if (next) {
      setName("");
      setProblem(null);
    }
  };
  const create = async (event: FormEvent) => {
    event.preventDefault();
    const wanted = name.trim();
    if (!wanted || busy) return;
    setBusy(true);
    // A "/" would make two folders of one name.
    const { code } = wanted.includes("/")
      ? { code: "name" }
      : await rpc
          .call("createFolder", { path: join(folder, wanted) })
          .catch((): { code?: string } => ({ code: "unavailable" }));
    setBusy(false);
    if (code) return setProblem(refusal(code));
    show(false);
    changed();
  };

  return (
    <>
      <Button type="button" variant="outline" size="sm" onClick={() => show(true)}>
        {strings.newFolder}
      </Button>
      <Dialog open={open} onOpenChange={show}>
        <DialogContent className="sm:max-w-sm" aria-describedby={undefined}>
          <form className="grid gap-4" onSubmit={create}>
            <DialogHeader>
              <DialogTitle>{strings.newFolder}</DialogTitle>
            </DialogHeader>
            <div className="space-y-2">
              <Input
                autoFocus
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
              <Button type="button" variant="outline" size="sm" onClick={() => show(false)}>
                {strings.cancel}
              </Button>
              <Button type="submit" size="sm" disabled={busy}>
                {strings.create}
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
            <Button type="button" size="sm" onClick={() => setNotAdded([])}>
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
            ? strings.replaceOne(placeFrom(folder, only.path).filter(Boolean).join(" / "))
            : strings.replaceMany(rows.length)}
        </DialogTitle>
        {only && <DialogDescription>{only.about}</DialogDescription>}
      </DialogHeader>
      {!only && <Names folder={folder} rows={rows} />}
      <DialogFooter>
        <Button type="button" variant="outline" size="sm" onClick={() => answer(false)}>
          {strings.cancel}
        </Button>
        <Button type="button" size="sm" onClick={() => answer(true)}>
          {strings.replace}
        </Button>
      </DialogFooter>
    </>
  );
}

function Names({ folder, rows }: { folder: string; rows: { path: string; about: string }[] }) {
  return (
    <ul className="max-h-64 divide-y divide-border overflow-y-auto rounded-md border border-border text-sm">
      {rows.map(({ path, about }, index) => {
        const [above, name] = placeFrom(folder, path);
        return (
          <li key={index} className="px-3 py-2">
            {/* On a long line the folders give way, the file's name stays. */}
            <p className="flex font-medium" title={above ? `${above} / ${name}` : name}>
              {above && <span className="min-w-0 truncate">{above}</span>}
              <span className="max-w-full shrink-0 overflow-hidden text-ellipsis whitespace-pre">
                {above && " / "}
                {name}
              </span>
            </p>
            <p className="text-xs text-muted-foreground">{about}</p>
          </li>
        );
      })}
    </ul>
  );
}

async function send({ path, file }: Picked, from: string | undefined, op: string) {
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
