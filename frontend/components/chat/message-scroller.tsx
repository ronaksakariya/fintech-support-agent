"use client";

import { ArrowDown } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { SourceChip } from "@/components/chat/source-chip";
import { ConfirmationSlip } from "@/components/chat/confirmation-slip";
import { CopyButton } from "@/components/chat/copy-button";
import { MeridianMark } from "@/components/meridian-mark";
import { ASSISTANT_NAME } from "@/lib/brand";
import { ReplyMarkdown } from "@/components/chat/reply-markdown";
import type { ChatMessage, ConfirmationSlip as Confirmation, RetryKind } from "@/lib/chat-reducer";
import type { MeResponse } from "@/lib/schemas";

type Props = {
  messages: ChatMessage[];
  toolStatus: string | null;
  waitingForFirstToken: boolean;
  streaming: boolean;
  confirmation: Confirmation | null;
  confirmationCard?: MeResponse["cards"][number];
  onDecision: (approved: boolean) => void;
  onRetry: (assistantId: string, retryKind: RetryKind) => void;
  onNewChat: () => void;
};

function ToolProgress({ label }: { label: string }) {
  return (
    <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status">
      <MeridianMark className="size-5" />
      {label}
      <span className="flex gap-1" aria-hidden="true">
        {[1, 2, 3].map((index) => <span className="thinking-dot size-1 rounded-full bg-primary" key={index} />)}
      </span>
    </p>
  );
}

export function MessageScroller({ messages, toolStatus, waitingForFirstToken, streaming, confirmation, confirmationCard, onDecision, onRetry, onNewChat }: Props) {
  const viewport = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const [showJump, setShowJump] = useState(false);
  const followOutput = useRef(true);
  const lastId = messages.at(-1)?.id;

  // A new turn, retry or explicit decision starts following the reply again.
  useLayoutEffect(() => {
    followOutput.current = true;
    const element = viewport.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [lastId]);

  // Resize events include streamed Markdown, late table layout and composer growth.
  useLayoutEffect(() => {
    const element = viewport.current;
    if (!element || !content.current) return;
    const observer = new ResizeObserver(() => {
      if (followOutput.current) element.scrollTop = element.scrollHeight;
      if (element.scrollHeight <= element.clientHeight) {
        followOutput.current = true;
        setShowJump(false);
      }
    });
    observer.observe(element);
    observer.observe(content.current);
    return () => observer.disconnect();
  }, []);

  function updateScrollPosition() {
    const element = viewport.current;
    if (!element) return;
    followOutput.current = element.scrollHeight - element.scrollTop - element.clientHeight <= 32;
    setShowJump(!followOutput.current);
  }

  function jumpToLatest() {
    const element = viewport.current;
    if (!element) return;
    followOutput.current = true;
    setShowJump(false);
    element.scrollTop = element.scrollHeight;
  }

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      <div
        className="chat-scroll min-h-0 flex-1 overflow-y-auto [scrollbar-gutter:stable_both-edges] focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-primary"
        onScroll={updateScrollPosition}
        ref={viewport}
        role="log"
        aria-label="Conversation messages"
        aria-live="off"
        tabIndex={0}
      >
        <div ref={content} className="mx-auto flex w-full max-w-[52rem] flex-col gap-7 px-4 py-6 sm:px-7 sm:py-10">
          {messages.map((message) => {
            if (message.role === "user") {
              return (
                <article className="chat-enter max-w-[min(87%,36rem)] self-end rounded-[20px] rounded-br-md bg-accent px-4 py-3 leading-6 whitespace-pre-wrap text-primary [overflow-wrap:anywhere]" key={message.id}>
                  {message.text}
                </article>
              );
            }
            if (!message.text && !message.error) return null;
            const retryKind = message.retryKind;
            return (
              <article key={message.id} className="chat-enter min-w-0">
                <div className="mb-2 flex items-center gap-2 text-sm font-semibold tracking-tight">
                  <MeridianMark className="size-6" /> {ASSISTANT_NAME}
                </div>
                {message.text && (
                  <>
                    <ReplyMarkdown text={message.text} />
                    {message.sources.length > 0 && (
                      <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Policy sources">
                        {message.sources.map((source) => <SourceChip key={source.chunk_id} source={source} />)}
                      </div>
                    )}
                    {(!streaming || message.id !== lastId) && (
                      <div className="mt-1 -mb-3"><CopyButton value={message.text} label="Copy response" /></div>
                    )}
                  </>
                )}
                {message.error && (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    <p className="rounded-xl bg-danger-background px-3 py-2 text-sm text-danger" role="alert">{message.error}</p>
                    {retryKind && (
                      <button className="chat-button border border-border px-3" onClick={() => retryKind === "new-chat" ? onNewChat() : onRetry(message.id, retryKind)} type="button">
                        {retryKind === "new-chat" ? "New chat" : retryKind === "confirmation-status" ? "Check result" : "Try again"}
                      </button>
                    )}
                  </div>
                )}
              </article>
            );
          })}
          {confirmation && <ConfirmationSlip card={confirmationCard} confirmation={confirmation} onDecision={onDecision} />}
          {(toolStatus || waitingForFirstToken) && <ToolProgress label={toolStatus ?? "Working on it"} />}
        </div>
      </div>
      {showJump && (
        <button className="absolute bottom-3 left-1/2 grid size-10 -translate-x-1/2 place-items-center rounded-full border border-border bg-card text-primary shadow-md transition-transform hover:-translate-y-0.5" onClick={jumpToLatest} type="button" aria-label="Jump to latest">
          <ArrowDown aria-hidden="true" size={18} />
        </button>
      )}
    </div>
  );
}
