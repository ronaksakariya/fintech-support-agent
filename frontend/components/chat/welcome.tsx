import { ArrowUpRight, ArrowLeftRight, CircleHelp, CreditCard, LockKeyhole, ReceiptText, Sparkle } from "lucide-react";
import { PayMark } from "@/components/app-header";
import type { MeResponse } from "@/lib/schemas";

type Props = {
  account: MeResponse | null;
  onSend: (prompt: string) => void;
};

export function Welcome({ account, onSend }: Props) {
  const failed = account?.recent_transactions.find((row) => row.status === "failed" && row.debited);
  const suggestions = [
    { title: "Transactions", prompt: "Show my recent transactions", icon: ArrowLeftRight, tone: "primary" },
    failed
      ? { title: "Failed payment", prompt: `Why was I debited for the failed payment at ${failed.merchant}?`, icon: ReceiptText, tone: "amber" }
      : { title: "Card status", prompt: "Is my card active?", icon: CreditCard, tone: "mint" },
    { title: "Card policy", prompt: "What is the card blocking policy?", icon: CircleHelp, tone: "primary" },
    { title: "Card security", prompt: "Block my card", icon: LockKeyhole, tone: "rose" },
  ];

  return (
    <div className="chat-scroll min-h-0 overflow-y-auto">
      <div className="chat-enter mx-auto w-full max-w-[46rem] px-4 pt-5 pb-3 sm:px-7 sm:pb-5">
        <div className="welcome-symbol relative mx-auto mb-5 w-fit">
          <PayMark className="size-14 sm:size-16" />
          <Sparkle className="absolute -top-1 -right-3 fill-current text-primary" size={17} aria-hidden="true" />
          <Sparkle className="absolute bottom-1 -left-3 fill-current text-primary/55" size={11} aria-hidden="true" />
        </div>
        <h1 className="text-center text-[clamp(1.65rem,3.3vw,2.25rem)] leading-tight font-semibold tracking-[-0.045em] text-balance">
          How can I help you today?
        </h1>
        <p className="mt-2.5 text-center text-sm text-balance text-muted-foreground sm:text-base">
          Ask about payments, cards or your account.
        </p>
        <div className="mt-6 grid grid-cols-2 gap-2.5 sm:mt-9 sm:gap-3">
          {suggestions.map(({ title, prompt, icon: Icon, tone }) => (
            <button
              className="quick-action group relative flex min-w-0 flex-col items-start gap-2 rounded-2xl border border-border bg-card p-3.5 text-left sm:flex-row sm:gap-3.5 sm:p-5"
              key={title}
              type="button"
              onClick={() => onSend(prompt)}
            >
              <span className="action-icon grid size-9 shrink-0 place-items-center rounded-xl sm:size-10" data-tone={tone}>
                <Icon size={19} strokeWidth={1.85} aria-hidden="true" />
              </span>
              <span className="min-w-0 pr-1 sm:pr-4">
                <span className="block text-sm font-semibold tracking-tight sm:text-[15px]">{title}</span>
                <span className="mt-1 block text-[13px] leading-5 text-muted-foreground [overflow-wrap:anywhere]">{prompt}</span>
              </span>
              <ArrowUpRight size={16} className="absolute top-4 right-3 text-muted-foreground/70 transition-transform group-hover:translate-x-0.5 group-hover:-translate-y-0.5 group-hover:text-primary sm:top-5 sm:right-4" aria-hidden="true" />
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
