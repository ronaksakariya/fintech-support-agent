"use client";

import { AlertCircle, Check, X } from "lucide-react";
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
  if (status === "failed") return "We couldn’t confirm the result.";
  return "Needs your confirmation";
}

export function ConfirmationSlip({
  confirmation,
  onDecision,
}: {
  confirmation: ConfirmationSlip;
  onDecision: (approved: boolean) => void;
}) {
  const waiting = confirmation.status === "waiting";
  if (!waiting) {
    const Icon = confirmation.status === "cancelled" ? X : confirmation.status === "failed" ? AlertCircle : Check;
    return (
      <div className={`flex w-fit items-center gap-2 rounded-md border border-border px-2.5 py-1.5 text-xs text-muted-foreground ${confirmation.status === "failed" ? "border-danger text-danger" : ""}`} role="status">
        <Icon aria-hidden="true" size={15} />
        <span>{statusCopy(confirmation.status)}</span>
        {confirmation.status === "approved" && <span className="border-l border-border pl-2">{actionLabel(confirmation.action)}</span>}
      </div>
    );
  }

  return (
    <section className="w-full max-w-[30rem] rounded-[10px] border border-border border-t-[3px] border-t-warning bg-card p-4 text-foreground shadow-[0_4px_16px_rgb(20_33_61_/_0.08)] dark:shadow-none" aria-label="Action confirmation">
      <p className="m-0 text-xs font-semibold text-warning">Needs your confirmation</p>
      <p className="mb-4 mt-2 text-[15px] font-medium leading-6">{confirmation.confirmation}</p>
      <div className="flex justify-end gap-2">
        <button className="inline-flex min-h-10 items-center justify-center rounded-md border border-input px-3 text-sm font-medium text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={() => onDecision(false)} type="button">Cancel</button>
        <button
          className={`inline-flex min-h-10 items-center justify-center rounded-md border px-3 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${confirmation.action === "block_card" ? "border-destructive bg-destructive text-destructive-foreground" : "border-primary bg-primary text-primary-foreground"}`}
          onClick={() => onDecision(true)}
          type="button"
        >
          {actionLabel(confirmation.action)}
        </button>
      </div>
    </section>
  );
}
