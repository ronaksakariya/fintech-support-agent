"use client";

import * as PopoverPrimitive from "@radix-ui/react-popover";

export const Popover = PopoverPrimitive.Root;
export const PopoverTrigger = PopoverPrimitive.Trigger;
export const PopoverAnchor = PopoverPrimitive.Anchor;

export function PopoverContent({ className, ...props }: React.ComponentProps<typeof PopoverPrimitive.Content>) {
  return (
    <PopoverPrimitive.Portal>
      <PopoverPrimitive.Content className={`z-[90] w-[min(20rem,calc(100vw-2rem))] rounded-[10px] border border-border bg-popover p-3.5 text-foreground ${className ?? ""}`} sideOffset={6} {...props} />
    </PopoverPrimitive.Portal>
  );
}
