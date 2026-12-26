import { useEffect, useRef, useState } from "react";
import {
  experimental_Icon as Icon,
  experimental_saveFile as saveFile,
  useBbNavigate,
  useRpc,
  type PluginNavPanelProps,
} from "@get-bb/plugin-sdk/app";
import { toast } from "sonner";
import { DelayedLoading } from "../components/ui/delayed-loading.js";
import { useIsCompactViewport } from "../components/ui/hooks/use-compact-viewport.js";
import { ResourceMeta } from "../components/ui/resource/atoms.js";
import {
  ResourceListPanel,
  ResourceListState,
  ResourceOverflowMenu,
  ResourceRow,
  ResourceRowDetailChevron,
} from "../components/ui/resource/row.js";
import { ResourceToolbar } from "../components/ui/resource/toolbar.js";
import { refusal, strings } from "../strings.js";
import { changed, useChanges } from "./changes.js";
import type { filesRpc, Row } from "./contract.js";
import { day, folderOf, join, size } from "./format.js";
import { Buttons, FILE_URL, PANEL } from "./toolbar.js";

type Shown = { folder: string; rows: Row[] } | { folder: string; code: string };

/** How soon the list looks again while the text of one of its documents is being read. */
const AGAIN = 5000;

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

  useEffect(() => {
    if (!shown || !("rows" in shown)) return;
    if (!shown.rows.some((row) => !row.folder && row.text === "waiting")) return;
    const timer = setTimeout(changed, AGAIN);
    return () => clearTimeout(timer);
  }, [shown]);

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
            <Icon name={EVERYONE} aria-hidden className="size-4 shrink-0" />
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
      <ResourceToolbar
        searchValue={search}
        searchPlaceholder={strings.search}
        onSearchChange={setSearch}
      />
      {!shown && (
        <DelayedLoading>
          <ResourceListState state="loading" message={strings.loading} />
        </DelayedLoading>
      )}
      {shown && "code" in shown && !gone && (
        <ResourceListState state="error" message={refusal(shown.code)} onRetry={changed} />
      )}
      {rows?.length === 0 && (
        <ResourceListState
          state="empty"
          message={wanted ? strings.nothingFound : strings.noFiles}
        />
      )}
      {rows && rows.length > 0 && (
        <ResourceListPanel>
          {rows.map((row) => (
            <FileRow key={row.name} row={row} path={join(folder, row.name)} />
          ))}
        </ResourceListPanel>
      )}
    </>
  );
}

function FileRow({ row, path }: { row: Row; path: string }) {
  const rpc = useRpc<typeof filesRpc>();
  const navigate = useBbNavigate();

  const remove = async () => {
    const { code } = await rpc
      .call("remove", { path })
      .catch((): { code?: string } => ({ code: "unavailable" }));
    // Already gone: the list shows it.
    if (!code) toast.success(strings.trashed(row.name));
    else if (code !== "missing") toast.error(refusal(code));
    changed();
  };

  const download = () =>
    void saveFile({ fileName: row.name, url: `${FILE_URL}?${new URLSearchParams({ path })}` });
  const menu = (
    <ResourceOverflowMenu
      label={strings.more(row.name)}
      items={[
        ...(row.folder
          ? []
          : [{ label: strings.download, icon: "Download", onSelect: download } as const]),
        {
          label: strings.delete,
          icon: "Trash2",
          tone: "destructive",
          onSelect: () => void remove(),
        },
      ]}
    />
  );

  return (
    <div className={OFF_SCREEN}>
      <ResourceRow
        leading={
          <Icon
            name={row.folder ? "Folder" : "File"}
            fallback="FileText"
            aria-hidden
            className="size-4 text-subtle-foreground"
          />
        }
        title={row.name}
        description={
          !row.folder && (
            <ResourceMeta
              items={[
                size(row.size),
                row.who === null ? day(row.time) : `${row.who}, ${day(row.time)}`,
                row.text === "unreadable" && strings.notReadable,
              ]}
            />
          )
        }
        openLabel={row.folder ? undefined : `${strings.download}: ${row.name}`}
        onOpen={row.folder ? () => navigate.toPluginPanel(PANEL, { subPath: path }) : download}
        actions={menu}
        actionsVisibility="always"
        // Empty for a file, so that every "…" stands on one line.
        trailingVisual={row.folder ? <ResourceRowDetailChevron /> : <span />}
      />
    </div>
  );
}

const OFF_SCREEN = "[contain-intrinsic-size:auto_62px] [content-visibility:auto]";

/** Registered with bb in app.tsx: from the mockup, bb has no icon for several people. */
export const EVERYONE = "1ma-team/everyone";
export function EveryoneIcon({ className }: { className?: string }) {
  return (
    <svg
      aria-hidden
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <circle cx="9" cy="8" r="3" />
      <path d="M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6M16 5.5a3 3 0 0 1 0 5M18 14.5c1.8.9 3 2.9 3 5.5" />
    </svg>
  );
}
