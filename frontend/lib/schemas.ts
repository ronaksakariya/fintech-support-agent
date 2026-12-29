import { z } from "zod";

export const demoUserSchema = z.object({
  id: z.string().uuid(),
  name: z.string().min(1),
  profile: z.string().min(1).optional(),
  scenario: z.string().min(1).optional(),
});

export const demoUsersSchema = z.array(demoUserSchema);

export const demoLoginRequestSchema = z.object({
  user_id: z.string().uuid(),
});

export const tokenResponseSchema = z.object({
  access_token: z.string().min(1),
  token_type: z.literal("bearer"),
  expires_in: z.number().int().positive(),
});

export const sessionResultSchema = z.object({ authenticated: z.literal(true) });

export const cardSchema = z.object({
  id: z.string().uuid(),
  last4: z.string().length(4),
  network: z.string().min(1),
  status: z.enum(["active", "blocked"]),
});

export const transactionSchema = z.object({
  id: z.string().uuid(),
  reference_code: z.string().min(1),
  merchant: z.string().min(1),
  category: z.string().min(1),
  direction: z.enum(["debit", "credit"]),
  transaction_type: z.string().min(1),
  payment_method: z.string().min(1),
  description: z.string(),
  amount_minor: z.number().int().nonnegative(),
  currency: z.string().length(3),
  status: z.enum(["success", "failed", "pending", "reversed"]),
  debited: z.boolean(),
  created_at: z.iso.datetime({ offset: true }),
});

export const meResponseSchema = z.object({
  id: z.string().uuid(),
  name: z.string().min(1),
  profile: z.string().min(1),
  balance_minor: z.number().int(),
  cards: z.array(cardSchema),
  recent_transactions: z.array(transactionSchema).max(10),
});

export const chatStreamRequestSchema = z.object({
  thread_id: z.string().min(1).max(128).optional(),
  message: z.string().min(1).max(4000),
});

export const chatResumeRequestSchema = z.object({
  thread_id: z.string().min(1).max(128),
  confirmation_id: z.string().uuid(),
  approved: z.boolean(),
});

const sourceSchema = z.object({
  document_title: z.string(),
  section_title: z.string(),
  chunk_id: z.string(),
});

const confirmationSchema = z.object({
  action: z.enum(["block_card", "raise_complaint", "create_ticket"]),
  confirmation_id: z.string().uuid(),
  confirmation: z.string().min(1),
  args: z.record(z.string(), z.unknown()),
});

export const chatEventSchema = z.discriminatedUnion("event", [
  z.object({ event: z.literal("token"), data: z.object({ text: z.string() }) }),
  z.object({ event: z.literal("sources"), data: z.object({ items: z.array(sourceSchema) }) }),
  z.object({ event: z.literal("tool_status"), data: z.object({ status: z.string() }) }),
  z.object({ event: z.literal("confirmation_required"), data: confirmationSchema }),
  z.object({ event: z.literal("done"), data: z.object({ thread_id: z.string().min(1).max(128) }) }),
  z.object({ event: z.literal("error"), data: z.object({ message: z.string(), code: z.string().optional() }) }),
]);

export type ChatEvent = z.infer<typeof chatEventSchema>;
export type ChatSource = z.infer<typeof sourceSchema>;
export type Confirmation = z.infer<typeof confirmationSchema>;

export type DemoUser = z.infer<typeof demoUserSchema>;
export type MeResponse = z.infer<typeof meResponseSchema>;
