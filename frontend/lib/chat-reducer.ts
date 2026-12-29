import type { ChatEvent, ChatSource, Confirmation, ConfirmationStatus } from "@/lib/schemas";

export type ChatPhase = "idle" | "streaming" | "awaiting_confirmation" | "resuming";
export type MessageRole = "user" | "assistant";
export type SlipStatus = "waiting" | "sending" | "approved" | "cancelled" | "not_applied" | "failed";
export type RetryKind = "message" | "confirmation-status" | "new-chat";

export type ChatMessage = {
  id: string;
  role: MessageRole;
  text: string;
  sources: ChatSource[];
  error?: string;
  retryKind?: RetryKind;
  requestText?: string;
};

export type ConfirmationSlip = Confirmation & { status: SlipStatus };

export type ChatState = {
  messages: ChatMessage[];
  phase: ChatPhase;
  threadId: string | null;
  activeAssistantId: string | null;
  toolStatus: string | null;
  confirmation: ConfirmationSlip | null;
  error: string | null;
  lastUserMessage: string | null;
};

export const initialChatState: ChatState = {
  messages: [],
  phase: "idle",
  threadId: null,
  activeAssistantId: null,
  toolStatus: null,
  confirmation: null,
  error: null,
  lastUserMessage: null,
};

export type ChatAction =
  | { type: "start_turn"; message: string; displayMessage: string; turnId?: string }
  | { type: "retry_turn"; assistantId: string }
  | { type: "event"; event: ChatEvent }
  | { type: "begin_resume" }
  | { type: "begin_confirmation_check"; assistantId: string }
  | { type: "confirmation_checked"; result: ConfirmationStatus }
  | { type: "stream_failed"; message: string; retryKind: RetryKind }
  | { type: "stop" }
  | { type: "clear" };

function updateActiveMessage(state: ChatState, update: (message: ChatMessage) => ChatMessage): ChatMessage[] {
  if (!state.activeAssistantId) return state.messages;
  return state.messages.map((message) =>
    message.id === state.activeAssistantId ? update(message) : message,
  );
}

const verifiedSlipStatus = {
  applied: "approved",
  declined: "cancelled",
  not_applied: "not_applied",
} as const;

const checkedSlipStatus = {
  ...verifiedSlipStatus,
  pending: "waiting",
  processing: "failed",
  unknown: "failed",
} as const;

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "start_turn": {
      const userId = crypto.randomUUID();
      const assistantId = action.turnId ?? crypto.randomUUID();
      return {
        ...state,
        messages: [
          ...state.messages,
          { id: userId, role: "user", text: action.displayMessage, sources: [] },
          { id: assistantId, role: "assistant", text: "", sources: [], requestText: action.message },
        ],
        phase: "streaming",
        activeAssistantId: assistantId,
        toolStatus: null,
        confirmation: null,
        error: null,
        lastUserMessage: action.message,
      };
    }
    case "retry_turn":
      return {
        ...state,
        messages: state.messages.map((message) => message.id === action.assistantId
          ? { ...message, text: "", sources: [], error: undefined, retryKind: undefined }
          : message),
        phase: "streaming",
        activeAssistantId: action.assistantId,
        toolStatus: null,
        confirmation: null,
        error: null,
      };
    case "event": {
      const event = action.event;
      if (event.event === "thread") return { ...state, threadId: event.data.thread_id };
      if (event.event === "token") {
        return {
          ...state,
          messages: updateActiveMessage(state, (message) => ({ ...message, text: message.text + event.data.text })),
          toolStatus: null,
          error: null,
        };
      }
      if (event.event === "sources") {
        return {
          ...state,
          messages: updateActiveMessage(state, (message) => ({ ...message, sources: event.data.items })),
        };
      }
      if (event.event === "tool_status") {
        return { ...state, toolStatus: event.data.status };
      }
      if (event.event === "confirmation_required") {
        return {
          ...state,
          phase: "awaiting_confirmation",
          confirmation: { ...event.data, status: "waiting" },
          toolStatus: null,
        };
      }
      if (event.event === "done") {
        const waiting = state.confirmation?.status === "waiting";
        const status = event.data.confirmation_status;
        return {
          ...state,
          threadId: event.data.thread_id,
          phase: waiting ? "awaiting_confirmation" : "idle",
          activeAssistantId: null,
          toolStatus: null,
          confirmation: state.confirmation && status
            ? { ...state.confirmation, status: verifiedSlipStatus[status] }
            : state.confirmation,
          error: null,
        };
      }

      const wasResuming = state.phase === "resuming";
      return {
        ...state,
        phase: "idle",
        activeAssistantId: null,
        toolStatus: null,
        error: event.data.message,
        confirmation: wasResuming && state.confirmation
          ? { ...state.confirmation, status: "failed" }
          : state.confirmation,
        messages: updateActiveMessage(state, (message) => ({
          ...message,
          error: event.data.message,
          retryKind: wasResuming ? "confirmation-status" : "message",
        })),
      };
    }
    case "begin_resume": {
      const assistantId = crypto.randomUUID();
      return {
        ...state,
        messages: [
          ...state.messages.map((message) => message.retryKind === "confirmation-status"
            ? { ...message, retryKind: undefined }
            : message),
          { id: assistantId, role: "assistant", text: "", sources: [] },
        ],
        phase: "resuming",
        activeAssistantId: assistantId,
        confirmation: state.confirmation ? { ...state.confirmation, status: "sending" } : null,
        error: null,
      };
    }
    case "begin_confirmation_check":
      return {
        ...state,
        phase: "resuming",
        activeAssistantId: action.assistantId,
        toolStatus: "Checking confirmation result",
        error: null,
      };
    case "confirmation_checked": {
      const { result } = action;
      const pending = result.status === "pending";
      const unresolved = result.status === "processing" || result.status === "unknown";
      const error = result.status === "processing"
        ? "The confirmation is still processing. Check the result again shortly."
        : unresolved ? "We couldn’t verify the result. Check again before requesting another action." : null;
      return {
        ...state,
        phase: pending ? "awaiting_confirmation" : "idle",
        activeAssistantId: null,
        toolStatus: null,
        confirmation: state.confirmation ? { ...state.confirmation, status: checkedSlipStatus[result.status] } : null,
        error,
        messages: updateActiveMessage(state, (message) => ({
          ...message,
          text: pending ? "This action is still awaiting confirmation." : result.message ?? "",
          sources: [],
          error: error ?? undefined,
          retryKind: unresolved ? "confirmation-status" : undefined,
        })),
      };
    }
    case "stream_failed": {
      const wasResuming = state.phase === "resuming";
      return {
        ...state,
        phase: "idle",
        activeAssistantId: null,
        toolStatus: null,
        error: action.message,
        messages: updateActiveMessage(state, (message) => ({
          ...message,
          error: action.message,
          retryKind: action.retryKind,
        })),
        confirmation: wasResuming && state.confirmation
          ? { ...state.confirmation, status: "failed" }
          : state.confirmation,
      };
    }
    case "stop":
      return {
        ...state,
        phase: "idle",
        activeAssistantId: null,
        toolStatus: null,
        error: "The reply stopped.",
        messages: updateActiveMessage(state, (message) => ({
          ...message,
          error: "The reply stopped.",
          retryKind: "message",
        })),
      };
    case "clear":
      return initialChatState;
  }
}
