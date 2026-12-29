"use client";

import { useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { ErrorNote } from "@/components/ui";
import { api, errorText } from "@/lib/api";

export default function LoginPage() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/auth/login", "POST", Object.fromEntries(new FormData(e.currentTarget)));
      router.replace("/candidates");
    } catch (err) {
      setError(errorText(err));
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center p-4">
      {/* method=post keeps credentials out of the URL if submitted before hydration */}
      <form method="post" onSubmit={submit} className="card flex w-full max-w-sm flex-col gap-4 p-6">
        <h1 className="text-xl font-semibold">Sign in to JobPilot AI</h1>
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          Email
          <input className="field" name="email" type="email" autoComplete="username" required />
        </label>
        <label className="flex flex-col gap-1.5 text-sm font-medium">
          Password
          <input className="field" name="password" type="password" autoComplete="current-password" required />
        </label>
        <ErrorNote>{error}</ErrorNote>
        <button className="btn btn-primary" disabled={busy}>{busy ? "Signing in…" : "Sign in"}</button>
      </form>
    </main>
  );
}
