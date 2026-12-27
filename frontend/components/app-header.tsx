import type { ReactNode } from "react";

export function PayMark({ className = "" }: { className?: string }) {
  return <span className={`pay-mark ${className}`} aria-hidden="true" />;
}

export function AppHeader({ children }: { children: ReactNode }) {
  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-2 border-b border-border bg-card px-3 sm:h-[4.25rem] sm:px-6">
      <div className="flex items-center gap-2.5">
        <PayMark className="size-8" />
        <span className="text-lg font-semibold tracking-[-0.045em]">DemoPay</span>
        <span className="ml-1 hidden border-l border-border pl-4 text-sm font-medium text-muted-foreground sm:block">AI Support</span>
      </div>
      {children}
    </header>
  );
}
