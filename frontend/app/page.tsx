"use client";

import { ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { AppHeader } from "@/components/app-header";
import { MeridianMark } from "@/components/meridian-mark";
import { ScenarioPicker } from "@/components/account/scenario-picker";
import { ThemeToggle } from "@/components/theme-toggle";

export default function Home() {
  const router = useRouter();
  const [sessionExpired, setSessionExpired] = useState(false);

  useEffect(() => {
    const task = window.setTimeout(() => {
      setSessionExpired(new URLSearchParams(window.location.search).get("session") === "expired");
    }, 0);
    return () => window.clearTimeout(task);
  }, []);

  return (
    <main className="min-h-dvh">
      <AppHeader><ThemeToggle /></AppHeader>
      <div className="mx-auto max-w-5xl px-4 pb-10 sm:px-7 sm:pb-12">
        <section aria-labelledby="picker-heading" className="relative mt-5 overflow-hidden rounded-[1.75rem] border border-border bg-card px-5 py-8 sm:mt-8 sm:px-9 sm:py-10">
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_top_right,var(--accent),transparent_67%)]" />
          <div className="relative max-w-xl">
            <MeridianMark className="mb-4 size-12" sizes="48px" />
            <h1 className="text-balance text-3xl leading-tight font-semibold tracking-tight sm:text-4xl" id="picker-heading">
              Explore a support scenario
            </h1>
            <p className="mt-2.5 max-w-md text-pretty text-sm text-muted-foreground sm:text-base">
              Pick a fictional account to investigate payments, check cards, or ask about a policy.
            </p>
          </div>
        </section>
        <div className="mt-7">
          {sessionExpired && (
            <p className="mb-5 rounded-xl bg-warning-background px-4 py-3 text-sm text-warning" role="status">
              Your demo session ended. Choose a customer again.
            </p>
          )}
          <ScenarioPicker onSelect={() => router.push("/chat")} />
        </div>
        <p className="mt-7 flex items-center gap-1.5 text-xs text-muted-foreground">
          <ShieldCheck aria-hidden="true" className="shrink-0" size={15} />
          Fictional accounts only. Never share an OTP, PIN, or CVV.
        </p>
      </div>
    </main>
  );
}
