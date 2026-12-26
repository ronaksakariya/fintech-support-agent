import type { ChatEvent, ChatSource, Confirmation } from "@/lib/schemas";

export type ChatPhase = "idle" | "streaming" | "awaiting_confirmation" | "resuming";
export type MessageRole = "user" | "assistant";
export type SlipStatus = "waiting" | "sending" | "approved" | "cancelled" | "failed";
export type RetryKind = "message" | "resume" | "new-chat";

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
  resumeDecision: boolean | null;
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
  resumeDecision: null,
  error: null,
  lastUserMessage: null,
};

export type ChatAction =
  | { type: "start_turn"; message: string; displayMessage: string }
  | { type: "retry_turn"; assistantId: string }
  | { type: "event"; event: ChatEvent }
  | { type: "begin_resume"; approved: boolean }
  | { type: "stream_failed"; message: string; retryKind: RetryKind }
  | { type: "stop" }
  | { type: "clear" };

function updateActiveMessage(state: ChatState, update: (message: ChatMessage) => ChatMessage): ChatMessage[] {
  if (!state.activeAssistantId) return state.messages;
  return state.messages.map((message) =>
    message.id === state.activeAssistantId ? update(message) : message,
  );
}

export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "start_turn": {
      const userId = crypto.randomUUID();
      const assistantId = crypto.randomUUID();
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
        resumeDecision: null,
        error: null,
        lastUserMessage: action.message,
      };
    }
    case "retry_turn": {
      const assistantId = crypto.randomUUID();
      return {
        ...state,
        messages: [
          ...state.messages.map((message) => message.id === action.assistantId
            ? { ...message, retryKind: undefined }
            : message),
          {
            id: assistantId,
            role: "assistant",
            text: "",
            sources: [],
            requestText: state.messages.find((message) => message.id === action.assistantId)?.requestText,
          },
        ],
        phase: "streaming",
        activeAssistantId: assistantId,
        toolStatus: null,
        confirmation: null,
        resumeDecision: null,
        error: null,
      };
    }
    case "event": {
      const event = action.event;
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
        return {
          ...state,
          threadId: event.data.thread_id,
          phase: waiting ? "awaiting_confirmation" : "idle",
          activeAssistantId: null,
          toolStatus: null,
          confirmation: state.confirmation?.status === "sending"
            ? { ...state.confirmation, status: state.resumeDecision ? "approved" : "cancelled" }
            : state.confirmation,
          resumeDecision: null,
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
          retryKind: wasResuming ? "resume" : "message",
        })),
      };
    }
    case "begin_resume": {
      const assistantId = crypto.randomUUID();
      return {
        ...state,
        messages: [
          ...state.messages.map((message) => message.retryKind === "resume"
            ? { ...message, retryKind: undefined }
            : message),
          { id: assistantId, role: "assistant", text: "", sources: [] },
        ],
        phase: "resuming",
        activeAssistantId: assistantId,
        resumeDecision: action.approved,
        confirmation: state.confirmation ? { ...state.confirmation, status: "sending" } : null,
        error: null,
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
