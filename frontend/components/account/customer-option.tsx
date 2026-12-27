import {
  ArrowRight, Banknote, Clock3, Copy, CreditCard, FileQuestion, TrendingUp,
  History, LoaderCircle, LockKeyhole, MessageSquareText, ReceiptText, UserRound,
  type LucideIcon,
} from "lucide-react";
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
};

export function CustomerOption({ user, pendingUserId, onSelect }: Props) {
  const Icon = icons[user.scenario ?? ""] ?? UserRound;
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
        <span className="block text-[15px] leading-5 font-semibold tracking-tight">{user.scenario ?? user.name}</span>
        {user.scenario && <span className="mt-1 block text-[13px] leading-5 text-muted-foreground">{user.name}{user.profile && ` · ${user.profile}`}</span>}
      </span>
      {pending ? (
        <LoaderCircle className="shrink-0 text-primary motion-safe:animate-spin" aria-label="Signing in" size={18} />
      ) : (
        <ArrowRight className="shrink-0 text-muted-foreground transition group-hover:text-primary motion-safe:group-hover:translate-x-0.5" aria-hidden="true" size={18} />
      )}
    </button>
  );
}
