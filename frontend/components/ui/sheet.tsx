"use client";

import * as Dialog from "@radix-ui/react-dialog";
import type { ComponentProps } from "react";

export const Sheet = Dialog.Root;
export const SheetTrigger = Dialog.Trigger;
export const SheetClose = Dialog.Close;
export const SheetTitle = Dialog.Title;
export const SheetDescription = Dialog.Description;

export function SheetContent({
  className,
  side = "right",
  children,
  ...props
}: ComponentProps<typeof Dialog.Content> & { side?: "left" | "right" }) {
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-[70] bg-[#0f1524]/[0.48]" />
      <Dialog.Content className={className ?? `fixed inset-y-0 ${side === "right" ? "right-0 border-l" : "left-0 border-r"} z-[71] w-[min(24rem,92vw)] overflow-y-auto border-border bg-card text-foreground duration-200 data-[state=open]:animate-in data-[state=open]:slide-in-from-right-4`} {...props}>
        {children}
      </Dialog.Content>
    </Dialog.Portal>
  );
}
