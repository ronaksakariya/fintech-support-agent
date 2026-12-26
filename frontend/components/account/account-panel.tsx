import { CreditCard, LockKeyhole } from "lucide-react";
import type { MeResponse } from "@/lib/schemas";

type Props = {
  account: MeResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
};

function transactionAmount(amountMinor: number, currency: string, debited: boolean) {
  const amount = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency,
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(amountMinor / 100);
  return `${debited ? "−" : "+"}${amount}`;
}

function transactionDate(value: string) {
  return new Intl.DateTimeFormat(undefined, {
    dateStyle: "medium",
    timeZone: Intl.DateTimeFormat().resolvedOptions().timeZone,
  }).format(new Date(value));
}

function statusLabel(status: string) {
  switch (status) {
    case "success": return "Completed";
    case "failed": return "Failed";
    case "pending": return "Pending";
    case "reversed": return "Reversed";
    default: return status;
  }
}

export function AccountPanel({ account, loading, error, onRetry }: Props) {
  return (
    <aside className="h-full min-h-0 overflow-y-auto overscroll-contain bg-card p-6 [color-scheme:light] dark:[color-scheme:dark]" aria-label="Account details">
      {loading ? (
        <div className="grid gap-4" role="status" aria-label="Loading account details" aria-live="polite">
          <div className="h-8 w-3/5 animate-pulse rounded-md bg-muted" />
          <div className="h-[148px] animate-pulse rounded-[14px] bg-muted" />
          <div className="h-6 w-[45%] animate-pulse rounded-md bg-muted" />
          <div className="h-15 animate-pulse rounded-md bg-muted" />
          <div className="h-15 animate-pulse rounded-md bg-muted" />
          <span className="sr-only">Loading account details</span>
        </div>
      ) : error ? (
        <div className="rounded-lg border border-danger p-4 text-sm text-danger" role="alert">
          <p className="mb-3">{error}</p>
          <button className="min-h-10 rounded-md border border-input px-3 text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={onRetry} type="button">Try again</button>
        </div>
      ) : account ? (
        <>
          <div className="sticky top-0 z-10 -mx-6 -mt-6 mb-7 bg-card px-6 pb-3 pt-6">
            <p className="mb-1 text-xs font-medium text-muted-foreground">Signed in as</p>
            <h2 className="text-xl font-semibold leading-7">{account.name}</h2>
          </div>

          <section aria-labelledby="cards-heading">
            <div className="mb-3 flex items-baseline justify-between gap-2">
              <h3 className="text-base font-semibold leading-6" id="cards-heading">Your cards</h3>
              <span className="text-xs text-muted-foreground">{account.cards.length}</span>
            </div>
            {account.cards.length === 0 ? (
              <p className="rounded-md border border-dashed border-border p-3.5 text-[13px] text-muted-foreground">No cards on this account.</p>
            ) : (
              <ul className="grid gap-3">
                {account.cards.map((card) => (
                  <li className={`flex min-h-[148px] flex-col justify-between rounded-[14px] p-4 text-white ${card.status === "blocked" ? "bg-[#53607a] dark:bg-[#36415a]" : "bg-[#14213d] shadow-[0_4px_16px_rgb(20_33_61_/_0.08)] dark:bg-[#243256] dark:shadow-none"}`} key={card.id}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-semibold uppercase tracking-[0.04em]">DemoPay</span>
                      {card.status === "blocked" ? (
                        <LockKeyhole aria-label="Blocked" size={16} />
                      ) : (
                        <CreditCard aria-hidden="true" size={17} />
                      )}
                    </div>
                    <span className="font-mono text-[17px] font-medium tracking-[0.1em]">•••• {card.last4}</span>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[13px]">{card.network}</span>
                      <span className={`inline-flex w-fit items-center rounded-full px-2 py-0.5 text-xs font-medium leading-4 ${card.status === "active" ? "bg-[#e5f4eb] text-[#17663a] dark:bg-[#12301f] dark:text-[#7fd8a0]" : "bg-[#fce9e7] text-[#9e1f18] dark:bg-[#3a1715] dark:text-[#ff9d96]"}`}>
                        {card.status === "active" ? "Active" : "Blocked"}
                      </span>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>

          <section className="mt-8" aria-labelledby="transactions-heading">
            <div className="mb-3 flex items-baseline justify-between gap-2">
              <h3 className="text-base font-semibold leading-6" id="transactions-heading">Recent transactions</h3>
              <span className="text-xs text-muted-foreground">Last {account.recent_transactions.length}</span>
            </div>
            {account.recent_transactions.length === 0 ? (
              <p className="rounded-md border border-dashed border-border p-3.5 text-[13px] text-muted-foreground">No recent transactions.</p>
            ) : (
              <ul className="m-0 grid list-none p-0">
                {account.recent_transactions.map((transaction) => (
                  <li className="grid gap-1 border-b border-border py-3" key={transaction.id}>
                    <div className="flex items-baseline justify-between gap-3">
                      <span className="overflow-hidden text-ellipsis whitespace-nowrap text-[13px] font-medium">{transaction.merchant}</span>
                      <span className="flex-none text-[13px] font-medium tabular-nums">{transactionAmount(
                        transaction.amount_minor,
                        transaction.currency,
                        transaction.debited,
                      )}</span>
                    </div>
                    <div className="flex items-baseline justify-between gap-3 text-[11px] text-muted-foreground">
                      <span>{transactionDate(transaction.created_at)}</span>
                      <span className="font-mono tabular-nums">{transaction.reference_code}</span>
                    </div>
                    <span className={`inline-flex w-fit items-center rounded-full px-2 py-0.5 text-xs font-medium leading-4 ${transaction.status === "success" ? "bg-success-background text-success" : transaction.status === "pending" ? "bg-warning-background text-warning" : transaction.status === "failed" ? "bg-danger-background text-danger" : "bg-muted text-muted-foreground"}`}>
                      {statusLabel(transaction.status)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      ) : null}
    </aside>
  );
}
