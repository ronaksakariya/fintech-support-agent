"use client";

import { Check, Monitor, Moon, Sun } from "lucide-react";
import { useTheme } from "next-themes";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

const choices = [
  { value: "light", label: "Light", Icon: Sun },
  { value: "dark", label: "Dark", Icon: Moon },
  { value: "system", label: "System", Icon: Monitor },
] as const;

export function ThemeToggle({ compact = false }: { compact?: boolean }) {
  const { setTheme, theme } = useTheme();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className={compact ? "chat-button" : "chat-button border border-border px-3"} type="button" aria-label="Choose theme">
          <Sun className="dark:hidden" aria-hidden="true" size={18} />
          <Moon className="hidden dark:block" aria-hidden="true" size={18} />
          {!compact && <span>Theme</span>}
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={6} className="z-50 min-w-40 rounded-2xl border border-border bg-popover p-1.5 text-sm text-foreground shadow-[var(--shadow)]">
        {choices.map(({ value, label, Icon }) => (
          <DropdownMenuItem
            className="flex min-h-10 w-full cursor-pointer items-center gap-2 rounded-xl px-3 outline-none data-[highlighted]:bg-accent data-[highlighted]:text-primary"
            key={value}
            onSelect={() => setTheme(value)}
          >
            <Icon aria-hidden="true" size={16} />
            <span>{label}</span>
            {theme === value && <Check aria-hidden="true" className="ml-auto text-primary" size={16} />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
