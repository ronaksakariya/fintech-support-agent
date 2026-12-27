import { Check, Copy } from "lucide-react";
import { useEffect, useState } from "react";

export function CopyButton({ value, label }: { value: string; label: string }) {
  const [feedback, setFeedback] = useState("");
  useEffect(() => {
    if (!feedback) return;
    const timeout = window.setTimeout(() => setFeedback(""), 2000);
    return () => window.clearTimeout(timeout);
  }, [feedback]);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value);
      setFeedback("Copied");
    } catch {
      setFeedback("Copy failed");
    }
  }

  return (
    <button type="button" aria-label={feedback || label} title={feedback || label} onClick={copy}
      className="inline-flex min-h-8 min-w-8 items-center justify-center gap-1 rounded-lg px-1 text-xs text-muted-foreground hover:bg-muted hover:text-foreground">
      {feedback === "Copied" ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
      <span aria-live="polite">{feedback}</span>
    </button>
  );
}
