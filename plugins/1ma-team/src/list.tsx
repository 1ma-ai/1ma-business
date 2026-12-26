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
import type { filesRpc, Row, Deleted } from "./contract.js";
import { day, folderOf, join, size, parent, place, TRASH } from "./format.js";
import { FileDialog, Restore, type Edit } from "./dialogs.js";
import { operation } from "./limits.js";
import { SettingsList, SettingsListItem } from "../components/ui/settings-section.js";
import { Buttons, FILE_URL, PANEL } from "./toolbar.js";

type Shown =
  | { folder: string; rows: (Row | Deleted)[]; people?: string[] }
  | { folder: string; code: string };

/** How soon the list looks again while the text of one of its documents is being read. */
const AGAIN = 5000;

/** The rows of one folder, read again after every change and when the window comes back. */
function useRows(folder: string) {
  const rpc = useRpc<typeof filesRpc>();
  const call = useRef(rpc.call);
  useEffect(() => {
    call.current = rpc.call;
  });
  const count = useChanges();
  const readRoot = useRef<() => Promise<Shown>>(null);
  const [shown, setShown] = useState<Shown | null>(null);

  useEffect(() => {
    let late = false;
    const read = async (path = folder) => {
      const rows: (Row | Deleted)[] = [];
      let people: string[] | undefined;
      let after: string | null = null;
      do {
        const page: Awaited<ReturnType<typeof rpc.call<"list" | "trash">>> =
          path === TRASH
            ? await call.current("trash", { after })
            : await call.current("list", { path, after });
        if ("code" in page) return { folder, code: page.code };
        people = page.people;
        rows.push(...page.items);
        after = page.next;
      } while (after && (path !== folder || !late));
      return { folder, rows, people };
    };
    readRoot.current = () => read("");
    read()
      .catch(() => ({ folder, code: "unavailable" }))
      .then((next) => late || setShown(next));
    return () => void (late = true);
  }, [folder, count]);

  useEffect(() => {
    if (!shown || !("rows" in shown)) return;
    if (!shown.rows.some((row) => "text" in row && row.text === "waiting")) return;
    const timer = setTimeout(changed, AGAIN);
    return () => clearTimeout(timer);
  }, [shown]);

  return { shown: shown?.folder === folder ? shown : null, readRoot };
}

const lock = (
  <svg aria-hidden viewBox="0 0 24 24" className="size-4 shrink-0 fill-none stroke-current">
    <g strokeWidth="1.6">
      <rect x="5" y="11" width="14" height="9" rx="2" />
      <path d="M8 11V8a4 4 0 0 1 8 0v3" />
    </g>
  </svg>
);

export function FilesPage({ subPath }: PluginNavPanelProps) {
  const folder = folderOf(subPath);
  const compact = useIsCompactViewport();
  const data = useRows(folder);
  const ready = data.shown && "rows" in data.shown && data.shown;
  const people = ready && ready.people;
  const all = <Icon name={EVERYONE} aria-hidden className="size-4 shrink-0" />;
  return (
    <div className="h-full overflow-y-auto p-4 md:p-5">
      <div className="mx-auto w-full max-w-3xl space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
            {folder !== TRASH && ready && (people ? lock : all)}
            {folder === TRASH
              ? strings.kept
              : ready && (people ? people.join(", ") : strings.everyone)}
          </p>
          {compact && <Buttons folder={folder} />}
        </div>
        {/* A search belongs to the folder it was typed in. */}
        <Folder key={folder} folder={folder} {...data} />
      </div>
    </div>
  );
}

function Folder({ folder, shown, readRoot }: { folder: string } & ReturnType<typeof useRows>) {
  const navigate = useBbNavigate();
  const rpc = useRpc<typeof filesRpc>();
  const [dialog, setDialog] = useState<Edit | null>(null);
  const trash = folder === TRASH;
  async function back({ item, path }: Pick<Deleted, "item" | "path">) {
    const reply = await rpc.call("untrash", { item }).catch(unavailable);
    if ("path" in reply) {
      if (parent(path) !== parent(reply.path))
        toast.success(strings.moved(place(parent(reply.path))));
    } else if (reply.code !== "missing") toast.error(refusal(reply.code));
    changed();
  }
  const [search, setSearch] = useState("");
  const gone = shown !== null && "code" in shown && shown.code === "missing" && folder !== "";

  useEffect(() => {
    if (gone) navigate.toPluginPanel(PANEL, { subPath: "", replace: true });
  }, [gone, navigate]);

  const folders = (rows: (Row | Deleted)[]) =>
    rows.filter((row) => row.folder && !("locked" in row && row.locked)).map((row) => row.name);
  const children = shown && "rows" in shown ? folders(shown.rows) : [];
  const Panel = trash ? SettingsList : ResourceListPanel;
  async function roots() {
    const root = await readRoot.current!();
    if ("code" in root) throw new Error(root.code);
    return folders(root.rows);
  }
  function edit(row: Row, kind: Edit["kind"]) {
    setDialog({ kind, row, id: operation(), children, folder, roots });
  }
  const close = () => setDialog(null);
  const wanted = search.trim().toLowerCase();
  const rows =
    shown && "rows" in shown
      ? shown.rows.filter(({ name }) => name.toLowerCase().includes(wanted))
      : null;
  return (
    <>
      {!trash && (
        <ResourceToolbar
          searchValue={search}
          searchPlaceholder={strings.search}
          onSearchChange={setSearch}
        />
      )}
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
          message={trash ? strings.emptyTrash : wanted ? strings.nothingFound : strings.noFiles}
        />
      )}
      {rows && rows.length > 0 && (
        <Panel>
          {rows.map((row) =>
            "item" in row ? (
              <SettingsListItem
                key={row.item}
                title={row.name}
                leading={<Icon name={row.folder ? "Folder" : "File"} />}
                description={row.who ? `${row.who}, ${day(row.time)}` : day(row.time)}
                control={<Restore onClick={() => void back(row)} />}
              />
            ) : (
              <FileRow
                key={row.name}
                row={row}
                path={join(folder, row.name)}
                back={back}
                canMove={!!folder || children.length > 0}
                edit={(kind) => edit(row, kind)}
              />
            ),
          )}
        </Panel>
      )}
      {dialog && <FileDialog key={dialog.id} {...dialog} close={close} />}
    </>
  );
}

const unavailable = () => ({ code: "unavailable" });

function FileRow(props: {
  row: Row;
  path: string;
  back(value: Pick<Deleted, "item" | "path">): Promise<void>;
  canMove: boolean;
  edit(kind: Edit["kind"]): void;
}) {
  const { row, path, back, canMove, edit } = props;
  const closed = row.folder && row.canOpen === false;
  const rpc = useRpc<typeof filesRpc>();
  const navigate = useBbNavigate();

  const remove = async () => {
    const reply = await rpc.call("remove", { path }).catch(unavailable);
    if ("item" in reply)
      toast.success(strings.trashed(row.name), {
        duration: 5000,
        action: { label: strings.undo, onClick: () => back({ item: reply.item, path }) },
      });
    else if (reply.code !== "missing") toast.error(refusal(reply.code));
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
          : [
              { label: strings.download, onSelect: download },
              { label: strings.versions, onSelect: () => edit("versions") },
            ]),
        { label: strings.rename, onSelect: () => edit("rename") },
        ...(!row.folder && canMove ? [{ label: strings.move, onSelect: () => edit("move") }] : []),
        {
          label: strings.delete,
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
          (row.folder && row.locked && lock) || (
            <Icon
              name={row.folder ? "Folder" : "File"}
              fallback="FileText"
              aria-hidden
              className="size-4 text-subtle-foreground"
            />
          )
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
        onOpen={() => {
          if (!row.folder) return download();
          if (!closed) navigate.toPluginPanel(PANEL, { subPath: path });
        }}
        actions={!closed && menu}
        actionsVisibility="always"
        // Empty for a file, so that every "…" stands on one line.
        trailingVisual={row.folder && !closed ? <ResourceRowDetailChevron /> : <span />}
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
