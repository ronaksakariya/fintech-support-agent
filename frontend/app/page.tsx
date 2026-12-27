"use client";

import { RefreshCw, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { AppHeader } from "@/components/app-header";
import { CustomerOption } from "@/components/account/customer-option";
import { ThemeToggle } from "@/components/theme-toggle";
import { demoUsersSchema, sessionResultSchema, type DemoUser } from "@/lib/schemas";

export default function Home() {
  const router = useRouter();
  const [users, setUsers] = useState<DemoUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [pendingUserId, setPendingUserId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [sessionExpired, setSessionExpired] = useState(false);

  useEffect(() => {
    const task = window.setTimeout(() => {
      setSessionExpired(new URLSearchParams(window.location.search).get("session") === "expired");
    }, 0);
    return () => window.clearTimeout(task);
  }, []);

  const loadUsers = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await fetch("/api/demo-users", { cache: "no-store", signal });
      if (!response.ok) throw new Error("Couldn’t load demo customers.");
      const parsed = demoUsersSchema.safeParse(await response.json());
      if (!parsed.success) throw new Error("The support service returned invalid customer data.");
      setUsers(parsed.data);
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") return;
      setError(cause instanceof Error ? cause.message : "Couldn’t load demo customers.");
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const task = window.setTimeout(() => void loadUsers(controller.signal), 0);
    return () => {
      window.clearTimeout(task);
      controller.abort();
    };
  }, [loadUsers, retry]);

  async function chooseCustomer(user: DemoUser) {
    setPendingUserId(user.id);
    setError(null);
    try {
      const response = await fetch("/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: user.id }),
      });
      const result: unknown = await response.json().catch(() => null);
      if (!response.ok || !sessionResultSchema.safeParse(result).success) {
        throw new Error("Couldn’t sign in to that demo customer. Try again.");
      }
      router.push("/chat");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Couldn’t sign in. Try again.");
      setPendingUserId(null);
    }
  }

  function retryLoad() {
    setError(null);
    setLoading(true);
    setRetry((value) => value + 1);
  }

  return (
    <main className="flex min-h-dvh flex-col">
      <AppHeader>
        <ThemeToggle />
      </AppHeader>
      <section className="mx-auto my-auto w-full max-w-3xl px-4 py-9 sm:px-6 sm:py-12" aria-labelledby="picker-heading">
        <h1 className="text-center text-3xl leading-tight font-semibold tracking-[-0.045em] text-balance sm:text-4xl" id="picker-heading">
          Choose a demo customer
        </h1>
        <p className="mt-2.5 mb-7 text-center text-sm text-balance text-muted-foreground sm:mb-9 sm:text-base">
          Choose a scenario to start a private session with fictional data.
        </p>
        {sessionExpired && (
          <p className="mb-5 rounded-xl bg-warning-background px-4 py-3 text-center text-sm text-warning" role="status">
            Your demo session ended. Choose a customer again.
          </p>
        )}

        {loading ? (
          <div className="grid gap-3 sm:grid-cols-2" role="status">
            <span className="sr-only">Loading demo customers</span>
            {Array.from({ length: 10 }, (_, index) => (
              <div key={index} className="flex h-20 items-center gap-3.5 rounded-2xl border border-border bg-card px-4 motion-safe:animate-pulse">
                <span className="size-11 rounded-full bg-muted" />
                <span className="grid flex-1 gap-2">
                  <span className="h-3.5 w-3/5 rounded bg-muted" />
                  <span className="h-3 w-2/5 rounded bg-muted" />
                </span>
              </div>
            ))}
          </div>
        ) : error || users.length === 0 ? (
          <div className="mx-auto max-w-md rounded-2xl border border-border bg-card p-6 text-center text-sm shadow-[var(--shadow)]" role={error ? "alert" : "status"}>
            <p className={error ? "text-danger" : "text-muted-foreground"}>
              {error ?? "No demo customers are available yet."}
            </p>
            <button className="chat-button mt-4 border border-input px-4" onClick={retryLoad} type="button">
              <RefreshCw aria-hidden="true" size={16} />
              Try again
            </button>
          </div>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2" role="group" aria-label="Demo customers">
            {users.map((user) => (
              <CustomerOption key={user.id} user={user} pendingUserId={pendingUserId} onSelect={chooseCustomer} />
            ))}
          </div>
        )}
        <p className="mt-7 flex items-center justify-center gap-1.5 text-center text-xs text-muted-foreground">
          <ShieldCheck aria-hidden="true" size={15} />
          Never share an OTP, PIN, or CVV in this demo.
        </p>
      </section>
    </main>
  );
}
