import { useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { flushSync } from "react-dom";
import { Button } from "../parts/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "../parts/components/ui/dialog";
import { useCopiedFeedback } from "../parts/components/ui/copy-button";
import { useCompactPointerCoarse } from "../parts/components/ui/hooks/use-pointer-coarse";
import { Input } from "../parts/components/ui/input";
import { SettingsList, SettingsListItem } from "../parts/components/ui/settings-section";
import { Brand, CardPage, Problem, updatingCard, Working } from "./frame";
import * as operations from "./operations";
import type { Link, List, Person, Question } from "./operations";
import { failed } from "./post";

const useView = () => useSyncExternalStore(operations.subscribe, operations.read);

export function Team({ company }: { company: string }) {
  const { list, card } = useView();
  if (card === "updating") return <CardPage company={company} {...updatingCard} />;
  if (card === "signed out")
    return <CardPage company={company} title="You’re signed out" note="Ask 1ma for a new link." />;
  if (card === "failed")
    return (
      <CardPage company={company}>
        <div className="mt-3">
          <Problem>{failed}</Problem>
        </div>
      </CardPage>
    );
  return list && <Page company={company} list={list} />;
}

function Page({ company, list: { people, key } }: { company: string; list: List }) {
  const { busy, working, error, replacing, dialog } = useView();
  // Where a field is as high as a finger needs it, the buttons beside it are too.
  const phone = useCompactPointerCoarse();
  const team = useRef<HTMLElement>(null);
  // The button behind the open dialog, and every control as they stood then.
  const pressed = useRef<Element | null>(null);
  const before = useRef<HTMLButtonElement[]>(null);
  useEffect(() => {
    if (dialog) {
      before.current ??= [...team.current!.querySelectorAll<HTMLButtonElement>("button, input")];
      return;
    }
    if (busy || !before.current) return;
    const all = before.current;
    before.current = null;
    const far = (node: HTMLButtonElement) =>
      Math.abs(all.indexOf(node) - all.indexOf(pressed.current as HTMLButtonElement));
    all
      .toSorted((a, b) => far(a) - far(b))
      .find((node) => node.isConnected && !node.disabled && node.offsetParent)
      ?.focus({ preventScroll: true });
  }, [dialog, busy]);

  const problem = (where: string) => (error?.where === where ? error.text : undefined);
  const line = (where: string) =>
    problem(where) && (
      <div className="mt-2">
        <Problem>{problem(where)}</Problem>
      </div>
    );
  const send = (action: () => void) => (event: FormEvent) => {
    event.preventDefault();
    action();
  };
  const provider = key && `${key.provider} API key`;
  return (
    <>
      <main
        id="team"
        ref={team}
        aria-busy={busy}
        onClickCapture={({ target }) => (pressed.current = (target as Element).closest("button"))}
        className="mx-auto max-w-2xl p-4 md:p-6"
      >
        <div className="flex items-center justify-between gap-3">
          <Brand company={company} />
          <Button
            id="enter"
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={operations.enter}
          >
            {working === "open" && <Working />}
            Open 1ma
          </Button>
        </div>
        <div id="open-error" className="flex justify-end">
          {line("open")}
        </div>
        <h1 className="mt-5 mb-3 text-xl font-semibold">Team</h1>
        <div id="people">
          <SettingsList>
            {people.map((person) => (
              <Row
                key={person.slug}
                person={person}
                busy={busy}
                working={working === person.slug}
                error={problem(person.slug)}
              />
            ))}
          </SettingsList>
        </div>
        <form
          id="invite"
          className="mt-3 flex items-center gap-2"
          onSubmit={send(operations.invite)}
        >
          <Input id="name" placeholder="Name" aria-label="Name" maxLength={60} disabled={busy} />
          <Button type="submit" size={phone ? "lg" : "default"} disabled={busy}>
            {working === "add" && <Working />}
            Invite
          </Button>
        </form>
        <div id="invite-error">{line("add")}</div>
        <h2 className="mt-8 mb-3 text-sm font-semibold">AI key</h2>
        <div id="saved" hidden={!key?.connected || replacing}>
          {key && (
            <SettingsList>
              <SettingsListItem
                title={key.provider}
                description={key.lastRefused || key.limitReached ? undefined : "Connected"}
                error={
                  key.lastRefused
                    ? "Key not accepted."
                    : key.limitReached
                      ? "Monthly limit reached"
                      : undefined
                }
                control={
                  <Button
                    id="replace"
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={busy}
                    onClick={() => {
                      flushSync(operations.replaceKey);
                      document.getElementById("key")!.focus();
                    }}
                  >
                    Replace
                  </Button>
                }
              />
            </SettingsList>
          )}
        </div>
        <form
          id="model"
          hidden={!key || (key.connected && !replacing)}
          className="flex flex-wrap items-center gap-2"
          onSubmit={send(operations.saveKey)}
        >
          <div className="min-w-48 flex-1">
            <Input
              id="key"
              type="password"
              placeholder={provider ?? undefined}
              aria-label={provider ?? undefined}
              maxLength={512}
              autoCapitalize="off"
              spellCheck={false}
              disabled={busy}
            />
          </div>
          <div className="flex gap-2">
            {key?.connected && (
              <Button
                id="cancel"
                type="button"
                variant="outline"
                size={phone ? "lg" : "default"}
                disabled={busy}
                onClick={() => {
                  flushSync(operations.keepKey);
                  document.getElementById("replace")!.focus();
                }}
              >
                Cancel
              </Button>
            )}
            <Button type="submit" size={phone ? "lg" : "default"} disabled={busy}>
              {working === "key" && <Working />}
              Save
            </Button>
          </div>
        </form>
        <div id="key-error">
          {key ? (
            line("key")
          ) : (
            <p className="mt-2 text-xs leading-snug text-destructive-text">{failed}</p>
          )}
        </div>
      </main>
      <Dialogs />
    </>
  );
}

function Muted({ children }: { children: string }) {
  return <span className="text-muted-foreground">{children}</span>;
}

function Row({
  person,
  busy,
  working,
  error,
}: {
  person: Person;
  busy: boolean;
  working: boolean;
  error?: string;
}) {
  const { name, admin, standing, days } = person;
  const removed = standing === "removed";
  const note = admin
    ? "Administrator"
    : removed
      ? `Removed. Erased in ${days} ${days === 1 ? "day" : "days"}`
      : standing === "invited"
        ? "Invited"
        : undefined;
  return (
    <SettingsListItem
      title={removed ? <Muted>{name}</Muted> : name}
      description={note}
      error={error}
      control={
        <>
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={busy}
            onClick={() => operations.newLink(person)}
          >
            {working && <Working />}
            New link
          </Button>
          {!admin && !removed && (
            <Button
              type="button"
              variant="outline"
              size="sm"
              disabled={busy}
              onClick={() => operations.remove(person)}
            >
              Remove
            </Button>
          )}
        </>
      }
    />
  );
}

// One dialog for all three, so that a phone's sheet is never mounted anew.
function Dialogs() {
  const { dialog, busy, error } = useView();
  const { copied, markCopied } = useCopiedFeedback();
  const [copiedIn, setCopiedIn] = useState<Link>();
  // A new object for each refusal, so that each one selects the link.
  const [refused, setRefused] = useState<{ dialog: Link }>();
  return (
    <Dialog open={dialog !== undefined}>
      <DialogContent
        hideCloseButton
        aria-busy={busy}
        onEscapeKeyDown={(event) => {
          event.preventDefault();
          operations.requestClose();
        }}
        onInteractOutside={(event) => event.preventDefault()}
      >
        {dialog?.kind === "question" && (
          <Asked
            key={dialog.n}
            dialog={dialog}
            busy={busy}
            error={error?.where === "dialog" ? error.text : undefined}
          />
        )}
        {dialog?.kind === "link" && (
          <Shown
            key={dialog.n}
            dialog={dialog}
            copied={copied && copiedIn === dialog}
            onCopied={() => {
              setCopiedIn(dialog);
              markCopied();
            }}
            refused={refused?.dialog === dialog ? refused : undefined}
            onRefused={() => setRefused({ dialog })}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function Words({ title, children }: { title: string; children: string }) {
  return (
    <DialogHeader>
      <DialogTitle>
        <span className="wrap-anywhere">{title}</span>
      </DialogTitle>
      <DialogDescription>
        <span className="wrap-anywhere">{children}</span>
      </DialogDescription>
    </DialogHeader>
  );
}

function Asked({ dialog, busy, error }: { dialog: Question; busy: boolean; error?: string }) {
  const first = useRef<HTMLButtonElement>(null);
  useEffect(() => first.current!.focus(), []);
  return (
    <>
      <Words title={dialog.title}>{dialog.note}</Words>
      {error && <Problem>{error}</Problem>}
      <DialogFooter>
        <Button
          ref={first}
          type="button"
          variant="outline"
          disabled={busy}
          onClick={() => operations.cancel(dialog)}
        >
          Cancel
        </Button>
        <Button
          type="button"
          variant={dialog.destructive ? "destructive" : "default"}
          disabled={busy}
          onClick={() => operations.confirm(dialog)}
        >
          {busy && <Working />}
          {dialog.text}
        </Button>
      </DialogFooter>
    </>
  );
}

function Shown({
  dialog,
  copied,
  onCopied,
  refused,
  onRefused,
}: {
  dialog: Link;
  copied: boolean;
  onCopied: () => void;
  refused?: object;
  onRefused: () => void;
}) {
  const phone = useCompactPointerCoarse();
  const field = useRef<HTMLInputElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    field.current!.value = operations.linkOf(dialog);
    // Otherwise the dialog starts in the field, scrolled to the end of the link. In the
    // field the link is selected: a person copies it themselves when the page may not.
    (refused ? field : button).current!.focus();
  }, [dialog, refused]);
  async function copy() {
    if (!operations.isOpen(dialog)) return;
    try {
      await navigator.clipboard.writeText(operations.linkOf(dialog));
      onCopied();
    } catch {
      // The phone may have been turned meanwhile, and the field is another one.
      onRefused();
    }
  }
  return (
    <>
      <Words title={dialog.title}>Works once, for 7 days.</Words>
      <div className="flex items-center gap-2">
        <Input
          ref={field}
          data-link
          readOnly
          aria-label="Link"
          onFocus={(event) => event.currentTarget.select()}
        />
        <Button ref={button} type="button" size={phone ? "lg" : "default"} onClick={copy}>
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={() => operations.done(dialog)}>
          Done
        </Button>
      </DialogFooter>
    </>
  );
}
