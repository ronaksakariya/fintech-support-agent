"use client";

import { ChevronRight, LoaderCircle, RefreshCw, UsersRound } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { ThemeToggle } from "@/components/theme-toggle";
import { demoUsersSchema, sessionResultSchema, type DemoUser } from "@/lib/schemas";

function initials(name: string): string {
  return name
    .trim()
    .split(/\s+/)
    .slice(0, 2)
    .map((part) => part[0]?.toLocaleUpperCase() ?? "")
    .join("");
}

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
    <main className="relative flex min-h-svh items-center justify-center px-5 py-8">
      <div className="absolute left-1/2 top-6 flex w-[min(calc(100%-2.5rem),27.5rem)] -translate-x-1/2 items-center justify-between">
        <span className="text-sm font-semibold tracking-[0.01em]">DemoPay support</span>
        <ThemeToggle />
      </div>
      <section className="w-full max-w-[27.5rem]" aria-labelledby="picker-heading">
        <div className="flex items-center gap-2 text-[13px] font-medium text-muted-foreground">
          <UsersRound aria-hidden="true" size={18} />
          <span>Customer support demo</span>
        </div>
        <h1 className="mt-4 text-[30px] font-semibold leading-9 tracking-[-0.025em]" id="picker-heading">Choose a demo customer</h1>
        <p className="mb-7 mt-2 text-sm text-muted-foreground">
          Fictional accounts. No real bank or money is involved.
        </p>
        {sessionExpired && (
          <p className="-mt-3 mb-4 border-l-2 border-warning bg-warning-background px-2.5 py-1.5 text-[13px] text-warning" role="status">
            Your demo session ended. Choose a customer again.
          </p>
        )}

        {loading ? (
          <div className="grid gap-2" role="status" aria-live="polite">
            <span className="h-16 animate-pulse rounded-[10px] border border-border bg-muted" />
            <span className="h-16 animate-pulse rounded-[10px] border border-border bg-muted" />
            <span className="h-16 animate-pulse rounded-[10px] border border-border bg-muted" />
            <span className="sr-only">Loading demo customers</span>
          </div>
        ) : error ? (
          <div className="rounded-[10px] border border-danger bg-card p-4 text-danger" role="alert">
            <p className="mb-3 text-sm">{error}</p>
            <button className="inline-flex min-h-10 items-center gap-2 rounded-md border border-input px-3 text-sm font-medium text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={retryLoad} type="button">
              <RefreshCw aria-hidden="true" size={16} />
              Try again
            </button>
          </div>
        ) : users.length === 0 ? (
          <div className="rounded-[10px] border border-border bg-card p-4" role="status">
            <p className="mb-3 text-sm text-muted-foreground">No demo customers are available yet.</p>
            <button className="inline-flex min-h-10 items-center gap-2 rounded-md border border-input px-3 text-sm font-medium text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={retryLoad} type="button">
              <RefreshCw aria-hidden="true" size={16} />
              Try again
            </button>
          </div>
        ) : (
          <div className="grid gap-2" aria-label="Demo customers">
            {users.map((user) => {
              const isPending = pendingUserId === user.id;
              return (
                <button
                  className="flex min-h-16 w-full items-center gap-3 rounded-[10px] border border-border bg-card px-3 text-left text-foreground transition-colors duration-150 hover:border-primary hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-wait disabled:opacity-[0.62]"
                  disabled={pendingUserId !== null}
                  key={user.id}
                  onClick={() => void chooseCustomer(user)}
                  type="button"
                >
                  <span className="grid size-10 flex-none place-items-center rounded-full border border-border bg-muted text-[13px] font-semibold" aria-hidden="true">{initials(user.name)}</span>
                  <span className="flex-1 text-sm font-medium">{user.name}</span>
                  {isPending ? (
                    <LoaderCircle className="animate-spin text-primary" aria-label="Signing in" size={18} />
                  ) : (
                    <ChevronRight aria-hidden="true" className="text-muted-foreground" size={18} />
                  )}
                </button>
              );
            })}
          </div>
        )}
        <p className="mt-6 text-center text-xs text-muted-foreground">Never share an OTP, PIN, or CVV in this demo.</p>
      </section>
    </main>
  );
}
