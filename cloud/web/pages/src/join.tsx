import { useState } from "react";
import { Button } from "../parts/components/ui/button";
import { CardPage, Problem, updatingCard, Working } from "./frame";
import { failed, post, updating } from "./post";

const cards = {
  ready: { title: "Your 1ma is ready" },
  starting: { title: "Your 1ma is starting", note: "Try again in a minute." },
  updating: updatingCard,
  dead: { title: "This link doesn’t work", note: "Ask your administrator for a new link." },
};

export function Join({ company }: { company: string }) {
  // The token stays in the address, so the page can be opened again until it is used.
  const invite = location.hash.slice(1);
  const [card, setCard] = useState<keyof typeof cards>(
    /^[a-f0-9]{64}$/.test(invite) ? "ready" : "dead",
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(false);

  async function open() {
    setBusy(true);
    setError(false);
    const reply = await post<{ url?: string; error?: string }>({ invite });
    if ("url" in reply && reply.url) return location.replace(reply.url);
    setBusy(false);
    // The button stays, so another try needs no reload.
    if (reply.error === "Denied") setCard("dead");
    else if (reply.error === updating) setCard("updating");
    else if (reply.error === "Try again in a minute") setCard("starting");
    else setError(true);
  }

  return (
    <CardPage company={company} busy={busy} {...cards[card]}>
      {card !== "dead" && (
        <div className="mt-4 w-full">
          <Button
            id="open"
            type="button"
            size="lg"
            className="w-full"
            disabled={busy}
            onClick={open}
          >
            {busy && <Working />}
            Open
          </Button>
        </div>
      )}
      {error && (
        <div id="error" className="mt-3">
          <Problem>{failed}</Problem>
        </div>
      )}
      {card === "ready" && (
        <small className="mt-3.5 text-xs text-muted-foreground">
          Your company can request a copy of your chats.
        </small>
      )}
    </CardPage>
  );
}
