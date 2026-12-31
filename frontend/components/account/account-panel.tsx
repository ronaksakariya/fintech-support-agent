import { ChevronDown, LockKeyhole, Wifi } from "lucide-react";
import { ResetDemo } from "@/components/account/reset-demo";
import { CopyButton } from "@/components/chat/copy-button";
import { TransactionStatus } from "@/components/account/transaction-status";
import { MeridianMark } from "@/components/meridian-mark";
import { BRAND_NAME } from "@/lib/brand";
import type { MeResponse } from "@/lib/schemas";

type Props = {
  account: MeResponse | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  resetDisabled: boolean;
};

function BankCard({ card, name }: { card: MeResponse["cards"][number]; name: string }) {
  const blocked = card.status === "blocked";
  return (
    <li className="bank-card" data-blocked={blocked}>
      <div className="flex items-center justify-between font-semibold tracking-tight">
        <span className="flex items-center gap-1.5"><MeridianMark className="size-6" />{BRAND_NAME}</span>
        <span className="text-lg font-bold tracking-tighter uppercase italic">{card.network}</span>
      </div>
      <div className="flex items-center gap-2" aria-hidden="true">
        <span className="bank-chip" />
        <Wifi className="rotate-90" size={17} />
      </div>
      <span className="font-mono text-[clamp(15px,1.25vw,18px)] tracking-[0.045em]">
        <span aria-hidden="true" className="opacity-85">•••• •••• •••• </span>{card.last4}
      </span>
      <div className="flex items-center justify-between gap-2">
        <span className="truncate text-[13px] font-medium">{name}</span>
        <span className="flex items-center gap-1.5 rounded-full border border-white/20 bg-black/20 px-2.5 py-1 text-xs font-medium">
          {blocked ? <LockKeyhole size={12} aria-hidden="true" /> : <span className="size-1.5 rounded-full bg-emerald-300" />}
          {blocked ? "Blocked" : "Active"}
        </span>
      </div>
    </li>
  );
}

function Transaction({ row }: { row: MeResponse["recent_transactions"][number] }) {
  const amount = new Intl.NumberFormat("en-IN", {
    style: "currency", currency: row.currency, minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(row.amount_minor / 100);
  const sign = row.status === "reversed" ? "" : row.direction === "credit" ? "+" : row.debited ? "−" : "";
  const method = { card: "Card", UPI: "UPI", ATM: "ATM", bank_transfer: "Bank transfer" }[row.payment_method];
  const date = new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(row.created_at));
  const initials = row.merchant.split(/\s+/).slice(0, 2).map((word) => word[0]).join("").toUpperCase();
  return (
    <li>
      <details className="group">
        <summary className="flex list-none items-center gap-2.5 rounded-lg py-3.5 hover:bg-muted/60 [&::-webkit-details-marker]:hidden">
          <span aria-hidden="true" className="merchant-avatar grid size-9 shrink-0 place-items-center rounded-full bg-muted text-xs font-semibold">{initials}</span>
          <span className="min-w-0 flex-1">
            <span className="block truncate text-sm font-medium group-open:whitespace-normal group-open:[overflow-wrap:anywhere]">{row.merchant}</span>
            <span className="mt-1 block truncate text-xs text-muted-foreground">{row.category} · {date}</span>
          </span>
          <span className="flex flex-col items-end gap-1">
            <span className="text-sm font-medium tabular-nums">{sign}{amount}</span>
            <TransactionStatus status={row.status} />
          </span>
          <ChevronDown size={14} className="shrink-0 text-muted-foreground transition-transform group-open:rotate-180" aria-hidden="true" />
        </summary>
        <div className="mb-3 rounded-xl bg-muted px-3 py-2 text-xs">
          <p className="font-medium">{row.description || row.merchant}</p>
          <p className="mt-1 text-muted-foreground">
            {row.category} · {method ?? row.payment_method} · {date}
          </p>
          {row.status === "failed" && <p className="mt-1">{row.debited ? "Amount debited" : "No debit"}</p>}
          <p className="mt-3 text-muted-foreground">Transaction reference</p>
          <div className="flex items-center justify-between gap-1">
            <code className="break-all">{row.reference_code}</code>
            <CopyButton value={row.reference_code} label="Copy transaction reference" />
          </div>
        </div>
      </details>
    </li>
  );
}

export function AccountPanel({ account, loading, error, onRetry, resetDisabled }: Props) {
  return (
    <aside className="chat-scroll h-full min-h-0 overflow-y-auto bg-card px-5 pb-6 sm:px-6" aria-label="Account details">
      {loading ? (
        <div className="grid gap-5 pt-6 motion-safe:animate-pulse" role="status" aria-label="Loading account details">
          <div className="h-11 w-3/4 rounded-xl bg-muted" />
          <div className="h-44 rounded-2xl bg-muted" />
          <div className="h-6 w-1/2 rounded-md bg-muted" />
          {[1, 2, 3].map((key) => <div className="h-12 rounded-xl bg-muted" key={key} />)}
        </div>
      ) : error ? (
        <div className="mt-16 rounded-xl bg-danger-background p-4 text-sm text-danger" role="alert">
          <p className="mb-2">{error}</p>
          <button className="chat-button px-3" onClick={onRetry} type="button">Try again</button>
        </div>
      ) : account ? (
        <>
          <div className="sticky top-0 z-10 flex items-center gap-3 bg-card py-5 pr-10 lg:pr-0">
            <span aria-hidden="true" className="grid size-10 shrink-0 place-items-center rounded-full bg-accent text-sm font-semibold text-primary">
              {account.name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase()}
            </span>
            <div className="min-w-0">
              <p className="text-xs text-muted-foreground">{account.profile}</p>
              <h2 className="truncate text-base font-semibold tracking-tight">{account.name}</h2>
            </div>
          </div>
          <div className="mb-5 flex flex-wrap items-center justify-between gap-2">
            <div>
              <p className="text-xs text-muted-foreground">Demo balance</p>
              <p className="mt-0.5 text-lg font-semibold tracking-tight tabular-nums">
                {new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" }).format(account.balance_minor / 100)}
              </p>
            </div>
            <ResetDemo disabled={resetDisabled} />
          </div>
          <section aria-label="Your cards">
            {account.cards.length === 0 ? (
              <p className="rounded-xl border border-dashed border-border p-4 text-sm text-muted-foreground">No cards on this account.</p>
            ) : (
              <ul className="grid gap-3">
                {account.cards.map((card) => <BankCard key={card.id} card={card} name={account.name} />)}
              </ul>
            )}
          </section>
          <section className="mt-7" aria-label="Recent transactions">
            <div className="mb-1 flex items-center justify-between">
              <h3 className="text-base font-semibold tracking-tight">Recent transactions</h3>
              <span className="text-xs text-muted-foreground">{account.recent_transactions.length}</span>
            </div>
            {account.recent_transactions.length === 0 ? (
              <p className="py-4 text-sm text-muted-foreground">No recent transactions.</p>
            ) : (
              <ul className="divide-y divide-border">
                {account.recent_transactions.map((row) => <Transaction key={row.id} row={row} />)}
              </ul>
            )}
          </section>
        </>
      ) : null}
    </aside>
  );
}
