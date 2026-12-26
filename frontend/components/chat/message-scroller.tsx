"use client";

import { ArrowDown } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { Streamdown } from "streamdown";
import { SourceChip } from "@/components/chat/source-chip";
import { ConfirmationSlip } from "@/components/chat/confirmation-slip";
import type { ConfirmationSlip as Confirmation } from "@/lib/chat-reducer";
import type { ChatMessage } from "@/lib/chat-reducer";
import type { RetryKind } from "@/lib/chat-reducer";

type Props = {
  messages: ChatMessage[];
  toolStatus: string | null;
  waitingForFirstToken: boolean;
  confirmation: Confirmation | null;
  onDecision: (approved: boolean) => void;
  onRetry: (assistantId: string, retryKind: RetryKind) => void;
  onNewChat: () => void;
};

export function MessageScroller({ messages, toolStatus, waitingForFirstToken, confirmation, onDecision, onRetry, onNewChat }: Props) {
  const viewport = useRef<HTMLDivElement>(null);
  const [showJump, setShowJump] = useState(false);
  const followOutput = useRef(true);
  const previousMessageCount = useRef(0);
  const previousConfirmationStatus = useRef<Confirmation["status"] | null>(null);
  const lastText = messages.at(-1)?.text ?? "";

  useLayoutEffect(() => {
    const newMessages = messages.slice(previousMessageCount.current);
    const sentMessage = newMessages.some((message) => message.role === "user");
    const retriedTurn = newMessages.some((message) => message.role === "assistant" && message.requestText !== undefined);
    const status = confirmation?.status ?? null;
    const confirmationChanged = status !== previousConfirmationStatus.current;
    previousMessageCount.current = messages.length;
    previousConfirmationStatus.current = status;

    if (sentMessage || retriedTurn || (confirmationChanged && (status === "waiting" || status === "sending"))) {
      followOutput.current = true;
    }

    const element = viewport.current;
    if (!element) return;
    const distanceFromBottom = element.scrollHeight - element.scrollTop - element.clientHeight;
    if (followOutput.current) {
      element.scrollTop = element.scrollHeight;
      setShowJump(false);
    } else {
      setShowJump(distanceFromBottom > 80);
    }
  }, [confirmation?.status, lastText, messages, toolStatus]);

  function updateScrollPosition() {
    const element = viewport.current;
    if (!element) return;
    followOutput.current = element.scrollHeight - element.scrollTop - element.clientHeight <= 80;
    setShowJump(!followOutput.current);
  }

  function jumpToLatest() {
    followOutput.current = true;
    setShowJump(false);
    viewport.current?.scrollTo({
      top: viewport.current.scrollHeight,
      behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
    });
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <div
        className="min-h-0 flex-1 overflow-y-auto overscroll-contain [scrollbar-gutter:stable] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-primary motion-safe:scroll-smooth"
        onScroll={updateScrollPosition}
        ref={viewport}
        role="log"
        aria-label="Conversation messages"
        aria-live="off"
        tabIndex={0}
      >
        <div className="flex min-h-full flex-col justify-end gap-6 px-3 py-6 sm:px-6">
          {messages.map((message) => {
            const retryKind = message.retryKind;
            return (
              <article className={`flex w-full ${message.role === "user" ? "justify-end" : "flex-col items-start"}`} key={message.id}>
              {message.role === "user" ? (
                <div className="max-w-[min(85%,35rem)] whitespace-pre-wrap break-words rounded-[10px] bg-accent px-3.5 py-2.5 text-[15px] leading-6">{message.text}</div>
              ) : message.text ? (
                <div className="w-full break-words text-[15px] leading-6 [&>:first-child]:mt-0">
                  <Streamdown skipHtml controls={false} components={{ img: () => null }}>
                    {message.text}
                  </Streamdown>
                  {message.sources.length > 0 && (
                    <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Policy sources">
                      {message.sources.map((source) => <SourceChip key={source.chunk_id} source={source} />)}
                    </div>
                  )}
                </div>
              ) : null}
              {message.role === "assistant" && message.error && (
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <p className="m-0 w-fit rounded-md bg-danger-background px-2.5 py-1.5 text-[13px] text-danger" role="alert">{message.error}</p>
                  {retryKind === "message" || retryKind === "resume" ? (
                    <button className="inline-flex min-h-9 items-center gap-2 rounded-md border border-input px-3 text-[13px] font-medium text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={() => onRetry(message.id, retryKind)} type="button">Retry</button>
                  ) : retryKind === "new-chat" ? (
                    <button className="inline-flex min-h-9 items-center rounded-md border border-input px-3 text-[13px] font-medium text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={onNewChat} type="button">New chat</button>
                  ) : null}
                </div>
              )}
              </article>
            );
          })}
          {confirmation && <ConfirmationSlip confirmation={confirmation} onDecision={onDecision} />}
          {(toolStatus || waitingForFirstToken) && (
            <p className="m-0 animate-pulse text-[13px] text-muted-foreground" role="status">
              {toolStatus ?? "Working on it"}
            </p>
          )}
        </div>
      </div>
      {showJump && (
        <button className="absolute bottom-4 right-4 grid size-10 place-items-center rounded-full border border-border bg-card text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={jumpToLatest} type="button" aria-label="Jump to latest">
          <ArrowDown aria-hidden="true" size={17} />
        </button>
      )}
    </div>
  );
}
