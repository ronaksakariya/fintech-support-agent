import type { ReactNode } from "react";
import { MeridianMark } from "@/components/meridian-mark";
import { BRAND_DESCRIPTOR, BRAND_NAME } from "@/lib/brand";

export function AppHeader({ children }: { children: ReactNode }) {
  return (
    <header className="flex h-16 shrink-0 items-center justify-between gap-2 border-b border-border bg-card px-3 sm:h-[4.25rem] sm:px-6">
      <div className="flex items-center gap-2.5">
        <MeridianMark className="size-9" sizes="36px" />
        <span className="text-lg font-semibold tracking-tight text-foreground">{BRAND_NAME}</span>
        <span className="ml-1 hidden border-l border-border pl-4 text-sm font-medium text-muted-foreground md:block">{BRAND_DESCRIPTOR}</span>
      </div>
      {children}
    </header>
  );
}
