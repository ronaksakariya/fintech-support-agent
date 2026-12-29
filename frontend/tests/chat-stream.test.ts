import { describe, expect, it } from "vitest";
import { chatReducer, initialChatState } from "@/lib/chat-reducer";
import { maskUserText } from "@/lib/chat-format";
import { parseSSEStream } from "@/lib/sse";

describe("chat streaming", () => {
  it("masks labeled secrets and keeps valid payment references", () => {
    const reference = "TX-123456789012345abcdefabc";
    const message = `Verification code is 123987, CVV: 332, password is: fake-secret. See ${reference}.`;
    const masked = maskUserText(message);
    expect(masked).toBe(`OTP [REDACTED], CVV [REDACTED], password [REDACTED] See ${reference}.`);
  });

  it("parses SSE events split across arbitrary network chunks", async () => {
    const text = [
      'event: token\ndata: {"text":"A streamed answer"}\n\n',
      'event: done\ndata: {"thread_id":"user:thread"}\n\n',
    ].join("");
    const bytes = new TextEncoder().encode(text);
    const chunks = [bytes.slice(0, 7), bytes.slice(7, 28), bytes.slice(28, 44), bytes.slice(44)];
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        for (const chunk of chunks) controller.enqueue(chunk);
        controller.close();
      },
    });

    const events = [];
    for await (const event of parseSSEStream(body)) events.push(event);

    expect(events).toEqual([
      { event: "token", data: { text: "A streamed answer" } },
      { event: "done", data: { thread_id: "user:thread" } },
    ]);
  });

  it("keeps the thread and confirmation waiting when done follows confirmation_required", () => {
    let state = chatReducer(initialChatState, {
      type: "start_turn",
      message: "Block my card",
      displayMessage: "Block my card",
    });
    state = chatReducer(state, {
      type: "event",
      event: {
        event: "confirmation_required",
        data: {
          confirmation_id: "b732fbb8-ca4b-4916-a154-0d406376cda9",
          action: "block_card",
          confirmation: "Block your Visa card ending 1234?",
          args: { card_id: "e12cdb4b-2780-4a74-bae5-a61cb1d722b4" },
        },
      },
    });
    state = chatReducer(state, {
      type: "event",
      event: { event: "done", data: { thread_id: "user:thread" } },
    });

    expect(state.phase).toBe("awaiting_confirmation");
    expect(state.threadId).toBe("user:thread");
    expect(state.confirmation?.status).toBe("waiting");
  });

  it("shows backend tool progress until the first answer token arrives", () => {
    let state = chatReducer(initialChatState, {
      type: "start_turn",
      message: "Show my transactions",
      displayMessage: "Show my transactions",
    });
    state = chatReducer(state, {
      type: "event",
      event: { event: "tool_status", data: { status: "Checking your transactions" } },
    });
    expect(state.toolStatus).toBe("Checking your transactions");

    state = chatReducer(state, {
      type: "event",
      event: { event: "token", data: { text: "Here are your transactions." } },
    });
    expect(state.toolStatus).toBeNull();
    expect(state.messages.at(-1)?.text).toBe("Here are your transactions.");
  });

  it("attaches policy source metadata to the current assistant reply", () => {
    let state = chatReducer(initialChatState, {
      type: "start_turn",
      message: "What is the card policy?",
      displayMessage: "What is the card policy?",
    });
    state = chatReducer(state, {
      type: "event",
      event: { event: "token", data: { text: "Cards can be blocked anytime." } },
    });
    state = chatReducer(state, {
      type: "event",
      event: {
        event: "sources",
        data: {
          items: [{
            document_title: "Card policy",
            section_title: "Blocking a card",
            chunk_id: "policy-card-blocking-01",
          }],
        },
      },
    });

    expect(state.messages.at(-1)?.sources).toEqual([{
      document_title: "Card policy",
      section_title: "Blocking a card",
      chunk_id: "policy-card-blocking-01",
    }]);
  });

  it("marks a confirmation as failed without retrying after a resume failure", () => {
    let state = chatReducer(initialChatState, {
      type: "start_turn",
      message: "Block my card",
      displayMessage: "Block my card",
    });
    state = chatReducer(state, {
      type: "event",
      event: {
        event: "confirmation_required",
        data: {
          confirmation_id: "b732fbb8-ca4b-4916-a154-0d406376cda9",
          action: "block_card",
          confirmation: "Block your Visa card ending 1234?",
          args: { card_id: "e12cdb4b-2780-4a74-bae5-a61cb1d722b4" },
        },
      },
    });
    state = chatReducer(state, { type: "begin_resume" });
    state = chatReducer(state, {
      type: "stream_failed",
      message: "We couldn’t confirm the result.",
      retryKind: "confirmation-status",
    });

    expect(state.confirmation?.status).toBe("failed");
    expect(state.error).toBe("We couldn’t confirm the result.");
    expect(state.phase).toBe("idle");
  });

  it("keeps partial text when stopped and retries without adding another user message", () => {
    let state = chatReducer(initialChatState, {
      type: "start_turn",
      message: "Show my recent transactions",
      displayMessage: "Show my recent transactions",
    });
    const userMessageId = state.messages[0]?.id;
    const assistantId = state.activeAssistantId;
    state = chatReducer(state, {
      type: "event",
      event: { event: "token", data: { text: "The first transaction is Metro Foods." } },
    });
    state = chatReducer(state, { type: "stop" });

    const stoppedReply = state.messages.find((message) => message.id === assistantId);
    expect(stoppedReply?.text).toBe("The first transaction is Metro Foods.");
    expect(stoppedReply?.error).toBe("The reply stopped.");
    expect(stoppedReply?.retryKind).toBe("message");

    state = chatReducer(state, { type: "retry_turn", assistantId: assistantId! });
    expect(state.activeAssistantId).toBe(assistantId);
    expect(state.messages.filter((message) => message.role === "user")).toHaveLength(1);
    expect(state.messages[0]?.id).toBe(userMessageId);
    expect(state.messages.at(-1)?.role).toBe("assistant");
    expect(state.messages.at(-1)?.requestText).toBe("Show my recent transactions");
    expect(state.phase).toBe("streaming");
  });

  it("checks a failed confirmation result without adding a user message", () => {
    let state = chatReducer(initialChatState, {
      type: "start_turn",
      message: "Block my card",
      displayMessage: "Block my card",
    });
    state = chatReducer(state, {
      type: "event",
      event: {
        event: "confirmation_required",
        data: {
          confirmation_id: "b732fbb8-ca4b-4916-a154-0d406376cda9",
          action: "block_card",
          confirmation: "Block your Visa card ending 1234?",
          args: { card_id: "e12cdb4b-2780-4a74-bae5-a61cb1d722b4" },
        },
      },
    });
    state = chatReducer(state, {
      type: "event",
      event: { event: "done", data: { thread_id: "user:thread" } },
    });
    state = chatReducer(state, { type: "begin_resume" });
    const failedAssistant = state.activeAssistantId;
    state = chatReducer(state, {
      type: "stream_failed",
      message: "We couldn’t confirm the result.",
      retryKind: "confirmation-status",
    });
    if (!failedAssistant) throw new Error("Expected a confirmation response message.");
    const userCountBeforeRetry = state.messages.filter((message) => message.role === "user").length;

    state = chatReducer(state, { type: "begin_confirmation_check", assistantId: failedAssistant });
    expect(state.messages.filter((message) => message.role === "user")).toHaveLength(userCountBeforeRetry);
    expect(state.threadId).toBe("user:thread");
    expect(state.phase).toBe("resuming");
    expect(state.activeAssistantId).toBe(failedAssistant);
    state = chatReducer(state, { type: "confirmation_checked", result: {
      status: "declined", message: "Cancelled. No changes were made.",
    } });
    expect(state.confirmation?.status).toBe("cancelled");
    expect(state.messages.at(-1)?.text).toBe("Cancelled. No changes were made.");
  });

  it("masks card-number runs before adding user text to the transcript", () => {
    expect(maskUserText("Please check 4111 1111 1111 1111 for me")).toBe(
      "Please check [CARD NUMBER REDACTED] for me",
    );
  });
});
