const statuses = {
  success: { label: "Completed", color: "bg-success-background text-success" },
  pending: { label: "Pending", color: "bg-warning-background text-warning" },
  failed: { label: "Failed", color: "bg-danger-background text-danger" },
  reversed: { label: "Reversed", color: "bg-accent text-primary" },
};

export function TransactionStatus({ status }: { status: string }) {
  const key = status.toLowerCase() === "completed" ? "success" : status.toLowerCase();
  if (!Object.hasOwn(statuses, key)) return <>{status}</>;
  const { label, color } = statuses[key as keyof typeof statuses];
  return (
    <span className={`inline-flex w-fit items-center gap-1.5 rounded-full px-2 py-0.5 text-[11px] leading-4 font-medium ${color}`}>
      <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />
      {label}
    </span>
  );
}
