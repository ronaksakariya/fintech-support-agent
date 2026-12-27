"use client";

import { ArrowUp, LoaderCircle, ShieldCheck, Square } from "lucide-react";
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
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      onSend(draft);
    }
  }

  return (
    <div className="composer mx-auto w-full max-w-[52rem] shrink-0 px-4 pt-2 pb-[calc(env(safe-area-inset-bottom)+1rem)] sm:px-7">
      <form className="composer-box flex items-end gap-2 rounded-[1.4rem] border border-input bg-card p-2 sm:p-2.5" onSubmit={submit}>
        <textarea
          aria-label="Message support"
          autoComplete="off"
          className="chat-scroll block max-h-[min(168px,28dvh)] min-h-11 min-w-0 flex-1 resize-none border-0 bg-transparent px-2.5 py-2.5 text-base leading-6 text-foreground outline-none placeholder:text-muted-foreground disabled:opacity-65"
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
          <button aria-label="Stop reply" className="chat-button bg-muted px-3" onClick={onStop} type="button">
            <Square aria-hidden="true" fill="currentColor" size={15} />
            <span>Stop</span>
          </button>
        ) : (
          <button aria-label="Send message" className="grid size-11 shrink-0 place-items-center rounded-full bg-primary text-primary-foreground transition hover:brightness-110 active:scale-95 disabled:cursor-default disabled:opacity-60" disabled={!draft.trim() || busy} type="submit">
            {resuming ? <LoaderCircle aria-hidden="true" className="animate-spin" size={17} /> : <ArrowUp aria-hidden="true" size={21} />}
            <span className="sr-only">Send</span>
          </button>
        )}
      </form>
      {draft.length > 3500 && <div className="px-2 pt-1 text-right text-xs tabular-nums text-muted-foreground">{draft.length} / 4,000</div>}
      <p className="mt-3 flex items-center justify-center gap-1.5 text-center text-[11px] text-muted-foreground sm:text-xs">
        <ShieldCheck size={14} aria-hidden="true" />
        Demo only. Never share an OTP, PIN, or CVV.
      </p>
    </div>
  );
}
