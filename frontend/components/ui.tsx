import type { ReactNode } from "react";

export function Badge({ tone = "muted", children }: { tone?: "good" | "muted"; children: ReactNode }) {
  return (
    <span className={`inline-flex items-center gap-1.5 text-sm ${tone === "good" ? "text-good" : "text-muted"}`}>
      <span aria-hidden className="size-1.5 rounded-full bg-current" />
      {children}
    </span>
  );
}

export function ErrorNote({ children }: { children: ReactNode }) {
  return children ? (
    <p role="alert" className="rounded-md border border-bad/40 px-3 py-2 text-sm text-bad">
      {children}
    </p>
  ) : null;
}
