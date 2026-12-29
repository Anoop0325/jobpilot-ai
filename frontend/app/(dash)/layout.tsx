"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ErrorNote } from "@/components/ui";
import { UserContext } from "@/components/user";
import { api, errorText, type User } from "@/lib/api";

const NAV = [
  { href: "/candidates", label: "Candidates" },
  { href: "/jobs", label: "Job discovery" },
];

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [user, setUser] = useState<User | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    api<User>("/auth/me").then(setUser, (e) => setError(errorText(e)));
  }, []);

  if (!user) return <main className="p-6 text-sm text-muted">{error ? <ErrorNote>{error}</ErrorNote> : "Loading…"}</main>;

  return (
    <UserContext value={user}>
      <div className="flex min-h-dvh flex-col md:flex-row">
        <aside className="flex items-center gap-4 border-b border-line bg-surface p-4 md:sticky md:top-0 md:h-dvh md:w-56 md:flex-col md:items-stretch md:border-r md:border-b-0">
          <span className="px-2 font-semibold">JobPilot AI</span>
          <nav className="flex flex-1 gap-1 md:flex-col">
            {NAV.map(({ href, label }) => {
              const current = pathname.startsWith(href);
              return (
                <Link key={href} href={href} aria-current={current ? "page" : undefined}
                  className={`rounded-md px-2 py-1.5 text-sm font-medium ${current ? "bg-canvas text-accent" : "text-muted hover:text-ink"}`}>
                  {label}
                </Link>
              );
            })}
          </nav>
          <span className="hidden truncate px-2 text-sm text-muted md:block" title={user.email}>{user.email}</span>
          <button className="btn" onClick={() => api("/auth/logout", "POST").then(() => router.replace("/login"), (e) => setError(errorText(e)))}>
            Sign out
          </button>
        </aside>
        <main className="mx-auto w-full max-w-5xl min-w-0 flex-1 p-4 md:p-8">
          <ErrorNote>{error}</ErrorNote>
          {children}
        </main>
      </div>
    </UserContext>
  );
}
