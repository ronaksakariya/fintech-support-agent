import {
  ArrowRight, Banknote, Clock3, Copy, CreditCard, FileQuestion, TrendingUp,
  History, LoaderCircle, LockKeyhole, MessageSquareText, ReceiptText, UserRound,
  type LucideIcon,
} from "lucide-react";
import { useId } from "react";
import type { DemoUser } from "@/lib/schemas";

const icons: Record<string, LucideIcon> = {
  "Failed payment": ReceiptText,
  "Pending payment": Clock3,
  "Duplicate charge": Copy,
  "Payment reversal": History,
  "Blocked card": LockKeyhole,
  "Multiple active cards": CreditCard,
  "Existing complaint": MessageSquareText,
  "Empty transaction history": FileQuestion,
  "Matching amounts": Banknote,
  "Unusual spending": TrendingUp,
};

type Props = {
  user: DemoUser;
  pendingUserId: string | null;
  onSelect: (user: DemoUser) => void;
  preview?: string;
  error?: string;
};

export function CustomerOption({ user, pendingUserId, onSelect, preview, error }: Props) {
  const Icon = icons[user.scenario ?? ""] ?? UserRound;
  const pending = pendingUserId === user.id;
  const id = useId();
  return (
    <div className="flex min-w-0 flex-col">
      <button
        aria-busy={pending}
        aria-describedby={error ? `${id}-error` : undefined}
        className={`group flex w-full flex-1 gap-3.5 rounded-2xl border border-border bg-card text-left shadow-[var(--shadow)] transition-colors enabled:hover:border-primary enabled:hover:bg-accent focus-visible:bg-accent aria-busy:border-primary aria-busy:bg-accent ${preview ? "flex-col items-start p-5 lg:min-h-48" : "min-h-20 items-center px-4 py-3"}`}
        disabled={pendingUserId !== null}
        onClick={() => onSelect(user)}
        type="button"
      >
        <span className={`flex shrink-0 items-center ${preview ? "w-full justify-between" : ""}`}>
          <span className="grid size-10 place-items-center rounded-xl bg-accent text-primary transition-colors group-hover:bg-primary group-hover:text-primary-foreground">
            <Icon size={20} strokeWidth={1.75} aria-hidden="true" />
          </span>
          {preview && <ArrowRight size={18} aria-hidden="true" className="text-primary" />}
        </span>
        <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
          <span className={`block font-semibold tracking-tight ${preview ? "text-base" : "text-sm"}`}>{user.scenario ?? user.name}</span>
          {user.scenario && (
            <span className="mt-1 block text-xs leading-5 text-muted-foreground">{user.name}{!preview && user.profile && ` · ${user.profile}`}</span>
          )}
          {preview && <span className="mt-2 block text-sm leading-snug text-muted-foreground">{preview}</span>}
        </span>
        {pending ? (
          <LoaderCircle className="shrink-0 text-primary motion-safe:animate-spin" aria-label="Signing in" size={18} />
        ) : !preview && (
          <ArrowRight className="shrink-0 text-muted-foreground group-hover:text-primary" aria-hidden="true" size={18} />
        )}
      </button>
      {error && <p className="mt-2 px-1 text-sm text-danger" id={`${id}-error`} role="alert">{error}</p>}
    </div>
  );
}
