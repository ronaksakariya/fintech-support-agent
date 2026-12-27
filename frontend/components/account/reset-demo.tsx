import * as Dialog from "@radix-ui/react-dialog";
import { RotateCcw } from "lucide-react";
import { useState } from "react";

export function ResetDemo({ disabled }: { disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  async function reset() {
    if (busy || disabled) return;
    setBusy(true);
    setFailed(false);
    try {
      const response = await fetch("/api/session", { method: "PUT" });
      if (response.status === 401) {
        window.location.replace("/?session=expired");
        return;
      }
      if (!response.ok) throw new Error();
      // Clear all local chat state, including pending approvals for the old visitor.
      window.location.reload();
    } catch {
      setBusy(false);
      setFailed(true);
    }
  }

  return (
    <Dialog.Root open={open} onOpenChange={(next) => {
      if (busy) return;
      setFailed(false);
      setOpen(next);
    }}>
      <Dialog.Trigger asChild>
        <button className="chat-button gap-1.5 px-2 text-xs text-primary" type="button" disabled={disabled}>
          <RotateCcw size={14} aria-hidden="true" />
          Reset demo
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[100] bg-black/45" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[101] w-[min(calc(100vw-2rem),26rem)] -translate-x-1/2 -translate-y-1/2 rounded-2xl border border-border bg-card p-6 text-foreground shadow-xl">
          <Dialog.Title className="font-semibold">Reset this demo?</Dialog.Title>
          <Dialog.Description className="mt-2 mb-5 text-sm text-muted-foreground">
            Restore this customer’s original account and clear your chat and changes. Other visitors won’t be affected.
          </Dialog.Description>
          {failed && <p role="alert" className="mb-4 text-sm text-danger">Couldn’t reset the demo. Try again.</p>}
          <div className="flex justify-end gap-2">
            <Dialog.Close asChild>
              <button className="chat-button border border-border px-4" type="button" disabled={busy}>Cancel</button>
            </Dialog.Close>
            <button className="chat-button bg-primary px-4 text-primary-foreground" type="button" disabled={busy} onClick={reset}>
              {busy ? "Resetting…" : "Reset account"}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
