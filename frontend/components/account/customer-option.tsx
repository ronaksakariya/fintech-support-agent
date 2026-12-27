import {
  ArrowRight, Banknote, Clock3, Copy, CreditCard, FileQuestion, Headphones,
  History, LoaderCircle, LockKeyhole, MessageSquareText, ReceiptText, UserRound,
  type LucideIcon,
} from "lucide-react";
import type { DemoUser } from "@/lib/schemas";

// Match stable IDs from backend/app/scripts/seed.py independently of sort order.
// These are demo topics, not live account status.
const scenarios: Record<string, { label: string; icon: LucideIcon }> = {
  "6f8caaef-41d3-5c1a-b0b5-d4cf436e2315": { label: "Failed payment", icon: ReceiptText },
  "636ba382-4abb-59a6-a78e-67bdcfef0242": { label: "Pending payment", icon: Clock3 },
  "8280f730-3c06-56aa-9133-0b4c893b0a16": { label: "Duplicate charge", icon: Copy },
  "c4c84b0f-ad03-5ddc-a86b-3fe0884a697a": { label: "Payment reversal", icon: History },
  "0b56e2d3-5742-5c5e-9fff-f280fef7a72e": { label: "Blocked card", icon: LockKeyhole },
  "2ff8aebe-552b-5581-b24d-35069389f581": { label: "Multiple cards", icon: CreditCard },
  "18944253-ab7b-5218-806b-e67519c0867d": { label: "Existing complaint", icon: MessageSquareText },
  "35c01955-33f3-5913-ad8b-84f8b9bc146b": { label: "Empty transaction history", icon: FileQuestion },
  "846c8a54-cdbd-5ae2-81e1-7aced92e3ad6": { label: "Matching amounts", icon: Banknote },
  "23790879-34d6-50f5-8a7a-d15fc8992f1a": { label: "General support", icon: Headphones },
};

type Props = {
  user: DemoUser;
  pendingUserId: string | null;
  onSelect: (user: DemoUser) => void;
};

export function CustomerOption({ user, pendingUserId, onSelect }: Props) {
  const scenario = scenarios[user.id];
  const Icon = scenario?.icon ?? UserRound;
  const pending = pendingUserId === user.id;
  return (
    <button
      className="group flex min-h-20 w-full items-center gap-3.5 rounded-2xl border border-border bg-card px-4 py-3 text-left shadow-[var(--shadow)] transition duration-200 enabled:hover:border-primary enabled:hover:bg-accent focus-visible:bg-accent disabled:cursor-wait aria-busy:border-primary aria-busy:bg-accent motion-safe:enabled:hover:-translate-y-0.5"
      type="button"
      onClick={() => onSelect(user)}
      disabled={pendingUserId !== null}
      aria-busy={pending}
    >
      <span className="grid size-11 shrink-0 place-items-center rounded-full bg-accent text-primary transition-colors group-hover:bg-primary group-hover:text-primary-foreground group-focus-visible:bg-primary group-focus-visible:text-primary-foreground">
        <Icon size={20} strokeWidth={1.75} aria-hidden="true" />
      </span>
      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <span className="block text-[15px] leading-5 font-semibold tracking-tight">{scenario?.label ?? user.name}</span>
        {scenario && <span className="mt-1 block text-[13px] leading-5 text-muted-foreground">{user.name}</span>}
      </span>
      {pending ? (
        <LoaderCircle className="shrink-0 text-primary motion-safe:animate-spin" aria-label="Signing in" size={18} />
      ) : (
        <ArrowRight className="shrink-0 text-muted-foreground transition group-hover:text-primary motion-safe:group-hover:translate-x-0.5" aria-hidden="true" size={18} />
      )}
    </button>
  );
}
