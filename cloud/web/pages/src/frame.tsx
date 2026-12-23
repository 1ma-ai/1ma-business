import type { ReactNode } from "react";
import mark from "../../../../core/plugins/1ma-brand/assets/icon.svg";
import { ActivityMotion } from "../parts/components/ui/activity-motion";
import { CardDescription, CardTitle } from "../parts/components/ui/card";

export function Brand({ company }: { company: string }) {
  return (
    <div className="flex min-w-0 items-center gap-2 text-sm font-medium">
      <span
        aria-hidden="true"
        className="size-4.5 shrink-0"
        dangerouslySetInnerHTML={{ __html: mark }}
      />
      <span className="min-w-0 wrap-anywhere">{company}</span>
    </div>
  );
}

// The one card of the join page, of the ended access and of a Team page without a list.
export function CardPage({
  company,
  title,
  note,
  busy,
  children,
}: {
  company: string;
  title?: string;
  note?: string;
  busy?: boolean;
  children?: ReactNode;
}) {
  return (
    <main
      id="card"
      aria-busy={busy}
      className="mx-auto flex min-h-dvh w-full max-w-88 flex-col items-center justify-center px-4 py-6 text-center text-base"
    >
      <Brand company={company} />
      {title && (
        <div className="mt-4">
          <CardTitle role="heading" aria-level={1}>
            {title}
          </CardTitle>
        </div>
      )}
      {note && (
        <div className="mt-2">
          <CardDescription>{note}</CardDescription>
        </div>
      )}
      {children}
    </main>
  );
}

export const updatingCard = { title: "1ma is updating", note: "Try again in a few minutes." };

export function Problem({ children }: { children?: string }) {
  return (
    <p role="alert" className="text-xs leading-snug wrap-anywhere text-destructive-text">
      {children}
    </p>
  );
}

// In a button, beside its text.
export function Working() {
  return <ActivityMotion motion="spin" icon="Spinner" aria-hidden />;
}
