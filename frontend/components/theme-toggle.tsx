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

export function ThemeToggle() {
  const { setTheme, theme } = useTheme();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button className="inline-flex min-h-10 items-center gap-2 rounded-md border border-input bg-card px-3 text-foreground hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary max-[540px]:size-10 max-[540px]:justify-center max-[540px]:px-0 [&>span]:max-[540px]:hidden" type="button" aria-label="Choose theme">
          <Sun aria-hidden="true" size={16} />
          <span>Theme</span>
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" sideOffset={6}>
          {choices.map(({ value, label, Icon }) => (
            <DropdownMenuItem
              className="flex min-h-10 w-full items-center gap-2 rounded px-2 text-left text-foreground hover:bg-muted data-[highlighted]:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary"
              key={value}
              onSelect={() => setTheme(value)}
            >
              <Icon aria-hidden="true" size={16} />
              <span>{label}</span>
              {theme === value ? <Check aria-hidden="true" size={16} /> : null}
            </DropdownMenuItem>
          ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
