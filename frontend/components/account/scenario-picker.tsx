"use client";

import { RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { CustomerOption } from "@/components/account/customer-option";
import { featuredScenarios } from "@/lib/scenarios";
import { demoUsersSchema, sessionResultSchema, type DemoUser } from "@/lib/schemas";

export function ScenarioPicker({ onSelect, onPendingChange }: {
  onSelect: () => void;
  onPendingChange?: (pending: boolean) => void;
}) {
  const [users, setUsers] = useState<DemoUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string>();
  const [retry, setRetry] = useState(0);
  const [pendingUserId, setPendingUserId] = useState<string | null>(null);
  const [failedUserId, setFailedUserId] = useState<string>();
  const selecting = useRef(false);

  useEffect(() => {
    const controller = new AbortController();

    async function loadUsers() {
      try {
        const response = await fetch("/api/demo-users", { cache: "no-store", signal: controller.signal });
        if (!response.ok) throw new Error("Couldn’t load demo customers.");
        const parsed = demoUsersSchema.safeParse(await response.json());
        if (!parsed.success) throw new Error("The support service returned invalid customer data.");
        if (!controller.signal.aborted) setUsers(parsed.data);
      } catch (cause) {
        if (!controller.signal.aborted) setLoadError(cause instanceof Error ? cause.message : "Couldn’t load demo customers.");
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }

    void loadUsers();
    return () => controller.abort();
  }, [retry]);

  async function chooseCustomer(user: DemoUser) {
    if (selecting.current) return;
    selecting.current = true;
    setFailedUserId(undefined);
    setPendingUserId(user.id);
    onPendingChange?.(true);
    try {
      const response = await fetch("/api/session", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: user.id }),
      });
      if (!response.ok || !sessionResultSchema.safeParse(await response.json()).success) throw new Error();
    } catch {
      setFailedUserId(user.id);
      setPendingUserId(null);
      selecting.current = false;
      onPendingChange?.(false);
      return;
    }
    onSelect();
    onPendingChange?.(false);
  }

  if (loading) {
    return (
      <div className="grid gap-3 sm:grid-cols-3" role="status">
        <span className="sr-only">Loading demo customers</span>
        {featuredScenarios.map(({ name }) => (
          <div key={name} className="grid min-h-32 gap-3 rounded-2xl border border-border bg-card p-5 motion-safe:animate-pulse">
            <span className="size-10 rounded-xl bg-muted" />
            <span className="h-3.5 w-3/5 rounded bg-muted" />
            <span className="h-3 w-4/5 rounded bg-muted" />
          </div>
        ))}
      </div>
    );
  }
  if (loadError || users.length === 0) {
    return (
      <div className="rounded-2xl border border-border bg-card p-6 text-center text-sm" role={loadError ? "alert" : "status"}>
        <p className={loadError ? "text-danger" : "text-muted-foreground"}>{loadError ?? "No demo customers are available yet."}</p>
        <button className="chat-button mt-3 border border-input px-4" onClick={() => {
          setLoadError(undefined);
          setLoading(true);
          setRetry((value) => value + 1);
        }} type="button">
          <RefreshCw aria-hidden="true" size={16} /> Try again
        </button>
      </div>
    );
  }

  const featured = featuredScenarios.flatMap((scenario) => {
    const user = users.find((candidate) => candidate.scenario === scenario.name);
    return user ? [{ user, preview: scenario.preview }] : [];
  });
  const others = users.filter((user) => !featured.some((entry) => entry.user.id === user.id));

  function option(user: DemoUser, preview?: string) {
    return <CustomerOption key={user.id} user={user} preview={preview} pendingUserId={pendingUserId}
      error={failedUserId === user.id ? "Couldn’t open this scenario. Try again." : undefined} onSelect={chooseCustomer} />;
  }

  return (
    <div className="space-y-7">
      {featured.length > 0 && (
        <section aria-label="Featured scenarios">
          <h2 className="mb-3 text-sm font-semibold">Featured scenarios</h2>
          <div className="grid gap-3 sm:grid-cols-3">{featured.map(({ user, preview }) => option(user, preview))}</div>
        </section>
      )}
      {others.length > 0 && (
        <section aria-label={featured.length ? "More scenarios" : "All scenarios"}>
          <h2 className="mb-3 text-sm font-semibold">{featured.length ? "More scenarios" : "All scenarios"}</h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">{others.map((user) => option(user))}</div>
        </section>
      )}
    </div>
  );
}
