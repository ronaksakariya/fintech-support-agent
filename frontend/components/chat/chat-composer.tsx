"use client";

import { ArrowUp, LoaderCircle, Square } from "lucide-react";
import type { FormEvent, KeyboardEvent, RefObject } from "react";

type Props = {
  draft: string;
  busy: boolean;
  streaming: boolean;
  resuming: boolean;
  textareaRef: RefObject<HTMLTextAreaElement | null>;
  onDraftChange: (value: string) => void;
  onResize: () => void;
  onSend: (message: string) => void;
  onStop: () => void;
};

export function ChatComposer({
  draft,
  busy,
  streaming,
  resuming,
  textareaRef,
  onDraftChange,
  onResize,
  onSend,
  onStop,
}: Props) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    onSend(draft);
  }

  function keyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      onSend(draft);
    }
  }

  return (
    <div className="shrink-0 border-t border-border px-3 pb-[calc(env(safe-area-inset-bottom)+0.5rem)] pt-3 sm:px-6">
      <form className="flex min-h-14 items-end gap-3 rounded-[10px] border border-input bg-card p-2 focus-within:border-primary focus-within:ring-2 focus-within:ring-primary" onSubmit={submit}>
        <textarea
          aria-label="Message support"
          autoComplete="off"
          className="block max-h-[168px] min-h-10 min-w-0 flex-1 resize-none border-0 bg-transparent px-2.5 py-2 text-[15px] leading-6 text-foreground outline-none placeholder:text-muted-foreground disabled:opacity-65 max-[1023px]:text-base"
          disabled={busy}
          maxLength={4000}
          onChange={(event) => { onDraftChange(event.target.value); onResize(); }}
          onKeyDown={keyDown}
          placeholder="Ask about your account…"
          ref={textareaRef}
          rows={1}
          value={draft}
        />
        {streaming ? (
          <button aria-label="Stop reply" className="inline-flex min-h-10 items-center justify-center gap-1.5 rounded-md border border-input px-2.5 text-[13px] font-medium text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={onStop} type="button">
            <Square aria-hidden="true" fill="currentColor" size={15} />
            <span>Stop</span>
          </button>
        ) : (
          <button aria-label="Send message" className="inline-flex min-h-10 min-w-10 items-center justify-center rounded-md bg-primary px-2.5 text-primary-foreground disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" disabled={!draft.trim() || busy} type="submit">
            {resuming ? <LoaderCircle aria-hidden="true" className="animate-spin" size={17} /> : <ArrowUp aria-hidden="true" size={18} />}
            <span className="sr-only">Send</span>
          </button>
        )}
      </form>
      {draft.length > 3500 && <div className="px-2 pt-1 text-right text-xs tabular-nums text-muted-foreground">{draft.length} / 4,000</div>}
      <p className="mb-0 mt-2 text-center text-xs text-muted-foreground">Demo only. Never share an OTP, PIN, or CVV.</p>
    </div>
  );
}
