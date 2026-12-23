import { useEffect, useRef, useState } from "react";
import {
  experimental_Icon as Icon,
  experimental_saveFile as saveFile,
  useBbNavigate,
  useRpc,
  type PluginNavPanelProps,
} from "@get-bb/plugin-sdk/app";
import { toast } from "sonner";
import { Button } from "../components/ui/button.js";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "../components/ui/dropdown-menu.js";
import { COARSE_POINTER_ROW_ACTION_SIZE_CLASS } from "../components/ui/coarse-pointer-sizing.js";
import { useIsCompactViewport } from "../components/ui/hooks/use-compact-viewport.js";
import { Input } from "../components/ui/input.js";
import { cn } from "../lib/utils.js";
import { refusal, strings } from "../strings.js";
import { changed, useChanges } from "./changes.js";
import type { filesRpc, Row } from "./contract.js";
import { day, folderOf, join, size } from "./format.js";
import { Buttons, FILE_URL, PANEL } from "./toolbar.js";

type Shown = { folder: string; rows: Row[] } | { folder: string; code: string };

/** The rows of one folder, read again after every change and when the window comes back. */
function useRows(folder: string): Shown | null {
  const rpc = useRpc<typeof filesRpc>();
  const call = useRef(rpc.call);
  useEffect(() => {
    call.current = rpc.call;
  });
  const count = useChanges();
  const [shown, setShown] = useState<Shown | null>(null);

  useEffect(() => {
    let late = false;
    const read = async () => {
      const rows: Row[] = [];
      let after: string | null = null;
      do {
        const page: Awaited<ReturnType<typeof rpc.call<"list">>> = await call.current("list", {
          path: folder,
          after,
        });
        if ("code" in page) return { folder, code: page.code };
        rows.push(...page.items);
        after = page.next;
      } while (after && !late);
      return { folder, rows };
    };
    read()
      .catch(() => ({ folder, code: "unavailable" }))
      .then((next) => late || setShown(next));
    return () => void (late = true);
  }, [folder, count]);

  return shown?.folder === folder ? shown : null;
}

export function FilesPage({ subPath }: PluginNavPanelProps) {
  const folder = folderOf(subPath);
  const compact = useIsCompactViewport();
  return (
    <div className="h-full overflow-y-auto p-4 md:p-5">
      <div className="mx-auto w-full max-w-3xl space-y-3">
        <div className="flex items-center justify-between gap-3">
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            <EveryoneIcon />
            {strings.everyone}
          </p>
          {compact && <Buttons folder={folder} />}
        </div>
        {/* A search belongs to the folder it was typed in. */}
        <Folder key={folder} folder={folder} />
      </div>
    </div>
  );
}

function Folder({ folder }: { folder: string }) {
  const navigate = useBbNavigate();
  const shown = useRows(folder);
  const [search, setSearch] = useState("");
  const gone = shown !== null && "code" in shown && shown.code === "missing" && folder !== "";

  useEffect(() => {
    if (gone) navigate.toPluginPanel(PANEL, { subPath: "", replace: true });
  }, [gone, navigate]);

  const wanted = search.trim().toLowerCase();
  const rows =
    shown && "rows" in shown
      ? shown.rows.filter(({ name }) => name.toLowerCase().includes(wanted))
      : null;
  return (
    <>
      <Input
        type="search"
        aria-label={strings.search}
        placeholder={strings.search}
        value={search}
        onChange={(event) => setSearch(event.target.value)}
      />
      {shown && "code" in shown && !gone && (
        <p role="alert" className="py-7 text-center text-sm text-destructive-text">
          {refusal(shown.code)}
        </p>
      )}
      {rows && (
        <ul className="divide-y divide-border rounded-md border border-border text-sm">
          {rows.map((row) => (
            <FileRow key={row.name} row={row} path={join(folder, row.name)} />
          ))}
          {rows.length === 0 && (
            <li className="px-3.5 py-7 text-center text-muted-foreground">
              {wanted ? strings.nothingFound : strings.noFiles}
            </li>
          )}
        </ul>
      )}
    </>
  );
}

function FileRow({ row, path }: { row: Row; path: string }) {
  const rpc = useRpc<typeof filesRpc>();
  const navigate = useBbNavigate();
  const name = <span className="min-w-0 flex-1 truncate font-medium">{row.name}</span>;

  const remove = async () => {
    const { code } = await rpc
      .call("remove", { path })
      .catch((): { code?: string } => ({ code: "unavailable" }));
    // Already gone: the list shows it.
    if (!code) toast.success(strings.trashed(row.name));
    else if (code !== "missing") toast.error(refusal(code));
    changed();
  };

  return (
    <li className="relative flex min-h-11 items-center gap-2.5 py-0.5 pr-1.5 pl-3.5 [contain-intrinsic-size:auto_44px] [content-visibility:auto]">
      {row.folder ? (
        <button
          type="button"
          className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 text-left after:absolute after:inset-0 after:content-[''] hover:after:bg-state-hover focus-visible:outline-none focus-visible:after:ring-1 focus-visible:after:ring-ring focus-visible:after:ring-inset"
          onClick={() => navigate.toPluginPanel(PANEL, { subPath: path })}
        >
          <Icon name="Folder" aria-hidden className="size-4 shrink-0 text-subtle-foreground" />
          {name}
        </button>
      ) : (
        <>
          <Icon
            name="File"
            fallback="FileText"
            aria-hidden
            className="size-4 shrink-0 text-subtle-foreground"
          />
          {name}
          <span className="shrink-0 text-xs text-muted-foreground max-sm:hidden">
            {size(row.size)}
          </span>
          <span className="max-w-1/2 shrink-0 truncate text-right text-xs text-muted-foreground sm:min-w-24">
            {row.who === null ? day(row.time) : `${row.who}, ${day(row.time)}`}
          </span>
        </>
      )}
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={strings.more(row.name)}
            className={cn("relative shrink-0", COARSE_POINTER_ROW_ACTION_SIZE_CLASS)}
          >
            <Icon name="MoreHorizontal" aria-hidden className="size-4" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">
          {!row.folder && (
            <DropdownMenuItem
              onSelect={() =>
                void saveFile({
                  fileName: row.name,
                  url: `${FILE_URL}?${new URLSearchParams({ path })}`,
                })
              }
            >
              {strings.download}
            </DropdownMenuItem>
          )}
          <DropdownMenuItem onSelect={() => void remove()}>{strings.delete}</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
    </li>
  );
}

/** From the mockup; bb has no icon for several people. */
function EveryoneIcon() {
  return (
    <svg
      aria-hidden
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="size-4 shrink-0"
    >
      <circle cx="9" cy="8" r="3" />
      <path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M16 5.5a3 3 0 0 1 0 5M18 14.5c1.8.9 3 2.9 3 5.5" />
    </svg>
  );
}
