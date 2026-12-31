export const featuredScenarios = [
  {
    name: "Failed payment",
    preview: "Trace a failed debit and find the reversal timeline in the policy.",
    prompt: "Find my failed debited transaction and show the refund policy with sources.",
  },
  {
    name: "Duplicate charge",
    preview: "Compare two matching payments and see when to raise a dispute.",
    prompt: "Check my last 30 days for duplicate payments and explain the dispute policy with sources.",
  },
  {
    name: "Multiple active cards",
    preview: "See which cards are active and learn how blocking a card works.",
    prompt: "How do I block my card?",
  },
] as const;
