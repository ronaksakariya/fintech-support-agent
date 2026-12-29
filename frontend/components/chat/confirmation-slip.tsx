"use client";

import { AlertCircle, Check, LoaderCircle, ShieldCheck, X } from "lucide-react";
import type { MeResponse } from "@/lib/schemas";
import type { ConfirmationSlip, SlipStatus } from "@/lib/chat-reducer";

function actionLabel(action: ConfirmationSlip["action"]) {
  if (action === "block_card") return "Block card";
  if (action === "raise_complaint") return "Raise complaint";
  return "Create ticket";
}

function statusCopy(status: SlipStatus) {
  if (status === "sending") return "Sending your decision…";
  if (status === "approved") return "You approved this request.";
  if (status === "cancelled") return "Request cancelled.";
  if (status === "not_applied") return "Request not applied.";
  if (status === "failed") return "We couldn’t confirm the result.";
  return "Needs your confirmation";
}

export function ConfirmationSlip({
  confirmation,
  card,
  onDecision,
}: {
  confirmation: ConfirmationSlip;
  card?: MeResponse["cards"][number];
  onDecision: (approved: boolean) => void;
}) {
  if (confirmation.status !== "waiting") {
    const Icon = { cancelled: X, failed: AlertCircle, not_applied: AlertCircle, approved: Check, sending: LoaderCircle }[confirmation.status];
    return (
      <div className={`chat-enter flex w-fit flex-wrap items-center gap-2 rounded-xl border border-border bg-card px-3 py-2 text-sm text-muted-foreground ${confirmation.status === "failed" ? "border-danger text-danger" : ""}`} role="status">
        <Icon className={confirmation.status === "sending" ? "motion-safe:animate-spin" : ""} aria-hidden="true" size={16} />
        <span>{statusCopy(confirmation.status)}</span>
        {confirmation.status === "approved" && <span className="border-l border-border pl-2">{actionLabel(confirmation.action)}</span>}
      </div>
    );
  }

  return (
    <section className="chat-enter w-full max-w-[30rem] rounded-2xl border border-border bg-card p-5 text-foreground shadow-[var(--shadow)]" aria-label="Action confirmation">
      <div className="flex items-center gap-2.5 text-sm font-semibold">
        <span className="grid size-9 place-items-center rounded-xl bg-accent text-primary">
          <ShieldCheck size={19} aria-hidden="true" />
        </span>
        Needs your confirmation
      </div>
      <p className="my-5 text-base leading-6 [overflow-wrap:anywhere]">{confirmation.confirmation}</p>
      {card && (
        <div className="mb-5 flex items-center gap-3 rounded-xl bg-muted p-3">
          <span className="grid h-7 w-11 place-items-center rounded-md bg-(image:--card-gradient)" aria-hidden="true">
            <span className="h-2.5 w-3 justify-self-start rounded-xs bg-amber-100/90 ml-1.5" />
          </span>
          <span className="text-sm font-medium">{card.network}</span>
          <span className="font-mono text-sm">•••• {card.last4}</span>
        </div>
      )}
      <div className="flex flex-wrap justify-end gap-2">
        <button className="inline-flex min-h-11 items-center justify-center rounded-xl border border-input px-4 text-sm font-medium text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={() => onDecision(false)} type="button">Cancel</button>
        <button
          className={`inline-flex min-h-11 items-center justify-center rounded-xl border px-4 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${confirmation.action === "block_card" ? "border-destructive bg-destructive text-destructive-foreground" : "border-primary bg-primary text-primary-foreground"}`}
          onClick={() => onDecision(true)}
          type="button"
        >
          {actionLabel(confirmation.action)}
        </button>
      </div>
    </section>
  );
}
