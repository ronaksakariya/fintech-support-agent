"use client";

import { ArrowLeftRight, Plus, UserRound, X } from "lucide-react";
import * as Dialog from "@radix-ui/react-dialog";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { AccountPanel } from "@/components/account/account-panel";
import { AppHeader } from "@/components/app-header";
import { Welcome } from "@/components/chat/welcome";
import { ChatComposer } from "@/components/chat/chat-composer";
import { MessageScroller } from "@/components/chat/message-scroller";
import { ThemeToggle } from "@/components/theme-toggle";
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { chatReducer, initialChatState, type RetryKind } from "@/lib/chat-reducer";
import { maskUserText } from "@/lib/chat-format";
import { parseSSEStream, retryWaitMessage } from "@/lib/sse";
import { meResponseSchema, type MeResponse } from "@/lib/schemas";

function getErrorMessage(response: Response) {
  if (response.status === 403) return "This chat isn’t available to you.";
  if (response.status === 429) return `You’ve sent too many messages. ${retryWaitMessage(response.headers.get("Retry-After"))}`;
  if (response.status === 502 || response.status === 503) return "Can’t reach the support service.";
  return "The reply stopped. Try again.";
}

export function ChatWorkspace() {
  const router = useRouter();
  const [chat, dispatch] = useReducer(chatReducer, initialChatState);
  const [draft, setDraft] = useState("");
  const [account, setAccount] = useState<MeResponse | null>(null);
  const [accountLoading, setAccountLoading] = useState(true);
  const [accountError, setAccountError] = useState<string | null>(null);
  const [accountRetry, setAccountRetry] = useState(0);
  const [accountReloadKey, setAccountReloadKey] = useState(0);
  const [leaveDialogOpen, setLeaveDialogOpen] = useState(false);
  const composer = useRef<HTMLTextAreaElement>(null);
  const abortController = useRef<AbortController | null>(null);
  const requestLock = useRef(false);
  const previousPhase = useRef(chat.phase);

  const loadAccount = useCallback(async (signal?: AbortSignal) => {
    try {
      const response = await fetch("/api/me", { cache: "no-store", signal });
      if (response.status === 401) {
        router.replace("/?session=expired");
        return;
      }
      if (!response.ok) throw new Error("Couldn’t load account details.");
      const parsed = meResponseSchema.safeParse(await response.json());
      if (!parsed.success) throw new Error("The support service returned invalid account data.");
      setAccount(parsed.data);
      setAccountError(null);
    } catch (cause) {
      if (cause instanceof DOMException && cause.name === "AbortError") return;
      setAccountError(cause instanceof Error ? cause.message : "Couldn’t load account details.");
    } finally {
      if (!signal?.aborted) setAccountLoading(false);
    }
  }, [router]);

  useEffect(() => {
    const controller = new AbortController();
    const task = window.setTimeout(() => void loadAccount(controller.signal), 0);
    return () => {
      window.clearTimeout(task);
      controller.abort();
    };
  }, [accountReloadKey, accountRetry, loadAccount]);

  useEffect(() => {
    if (previousPhase.current !== "idle" && chat.phase === "idle") {
      window.requestAnimationFrame(() => composer.current?.focus());
    }
    previousPhase.current = chat.phase;
  }, [chat.phase]);

  function refreshAccount() {
    setAccountReloadKey((value) => value + 1);
  }

  async function readStream(response: Response, controller: AbortController, duringResume = false) {
    if (!response.body) throw new Error("The support service returned an empty stream.");
    let completed = false;
    let receivedError = false;
    let confirmationSeen = false;
    for await (const event of parseSSEStream(response.body)) {
      if (event.event === "error") {
        receivedError = true;
        const stale = event.data.code === "stale_confirmation";
        dispatch({
          type: "stream_failed",
          message: duringResume && !stale ? "We couldn’t confirm the result." : event.data.message,
          retryKind: stale || event.data.code === "context_limit" ? "new-chat" : duringResume ? "resume" : "message",
        });
        if (!duringResume || confirmationSeen) refreshAccount();
        continue;
      }
      if (event.event === "confirmation_required") confirmationSeen = true;
      dispatch({ type: "event", event });
      if (event.event === "done") completed = true;
    }
    if (!completed && !receivedError && !controller.signal.aborted) {
      dispatch({
        type: "stream_failed",
        message: duringResume ? "We couldn’t confirm the result." : "The reply stopped.",
        retryKind: duringResume ? "resume" : "message",
      });
      if (!duringResume || confirmationSeen) refreshAccount();
    }
    return completed;
  }

  async function sendMessage(message: string, retryAssistantId?: string) {
    const trimmed = message.trim();
    if (!trimmed || chat.phase !== "idle" || requestLock.current) return;
    const safeMessage = maskUserText(trimmed);
    requestLock.current = true;
    if (retryAssistantId) {
      dispatch({ type: "retry_turn", assistantId: retryAssistantId });
    } else {
      dispatch({ type: "start_turn", message: safeMessage, displayMessage: safeMessage });
    }
    setDraft("");
    if (composer.current) composer.current.style.height = "auto";

    const controller = new AbortController();
    abortController.current = controller;
    try {
      const response = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ thread_id: chat.threadId ?? undefined, message: safeMessage }),
        signal: controller.signal,
      });
      if (response.status === 401) {
        router.replace("/?session=expired");
        return;
      }
      if (!response.ok) {
        dispatch({
          type: "stream_failed",
          message: getErrorMessage(response),
          retryKind: response.status === 403 ? "new-chat" : "message",
        });
        refreshAccount();
        return;
      }
      await readStream(response, controller);
    } catch {
      if (!controller.signal.aborted) {
        dispatch({ type: "stream_failed", message: "Can’t reach the support service.", retryKind: "message" });
        refreshAccount();
      }
    } finally {
      requestLock.current = false;
      if (abortController.current === controller) abortController.current = null;
    }
  }

  function stopReply() {
    abortController.current?.abort();
    dispatch({ type: "stop" });
    refreshAccount();
  }

  function retryFailedTurn(assistantId: string, retryKind: RetryKind) {
    if (retryKind === "new-chat") {
      startNewChat();
      return;
    }
    if (retryKind === "resume") {
      if (chat.resumeDecision !== null) void resumeConfirmation(chat.resumeDecision, true);
      return;
    }
    const message = chat.messages.find((item) => item.id === assistantId)?.requestText;
    if (message) void sendMessage(message, assistantId);
  }

  function startNewChat() {
    if (chat.confirmation?.status === "waiting") {
      setLeaveDialogOpen(true);
      return;
    }
    if (chat.phase === "streaming") stopReply();
    dispatch({ type: "clear" });
    setDraft("");
    if (composer.current) composer.current.style.height = "auto";
  }

  async function resumeConfirmation(approved: boolean, retry = false) {
    const confirmation = chat.confirmation;
    const waiting = chat.phase === "awaiting_confirmation" && confirmation?.status === "waiting";
    const retrying = retry && chat.phase === "idle" && confirmation?.status === "failed" && chat.resumeDecision === approved;
    if (!confirmation || (!waiting && !retrying) || !chat.threadId || requestLock.current) return;
    requestLock.current = true;
    dispatch({ type: "begin_resume", approved });
    const controller = new AbortController();
    abortController.current = controller;
    try {
      const response = await fetch("/api/chat/resume", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ thread_id: chat.threadId, confirmation_id: confirmation.confirmation_id, approved }),
        signal: controller.signal,
      });
      if (response.status === 401) {
        router.replace("/?session=expired");
        return;
      }
      if (!response.ok) {
        dispatch({ type: "stream_failed", message: "We couldn’t confirm the result.", retryKind: "resume" });
        return;
      }
      await readStream(response, controller, true);
    } catch {
      if (!controller.signal.aborted) {
        dispatch({
          type: "stream_failed",
          message: "We couldn’t confirm the result.",
          retryKind: "resume",
        });
      }
    } finally {
      refreshAccount();
      requestLock.current = false;
      if (abortController.current === controller) abortController.current = null;
    }
  }

  function leaveUnconfirmed() {
    setLeaveDialogOpen(false);
    dispatch({ type: "clear" });
    setDraft("");
  }

  function retryAccount() {
    setAccountLoading(true);
    setAccountError(null);
    setAccountRetry((value) => value + 1);
  }

  function resizeComposer() {
    const element = composer.current;
    if (!element) return;
    element.style.height = "auto";
    element.style.height = `${Math.min(element.scrollHeight, 6 * 24 + 24)}px`;
  }

  const busy = chat.phase !== "idle";
  const showWaiting = chat.phase === "streaming" && !chat.messages.at(-1)?.text && !chat.toolStatus;
  const empty = chat.messages.length === 0;
  const accountPanel = (
    <AccountPanel resetDisabled={chat.phase === "streaming" || chat.phase === "resuming"} account={account} loading={accountLoading} error={accountError} onRetry={retryAccount} />
  );

  return (
    <main className="support-workspace flex h-dvh min-h-0 flex-col overflow-hidden bg-background text-foreground">
      <AppHeader>
        <div className="flex items-center gap-0.5 sm:gap-2">
          <button className="chat-button border-border sm:border sm:px-3.5" aria-label="New chat" disabled={chat.phase === "resuming"} onClick={startNewChat} type="button">
            <Plus aria-hidden="true" size={18} />
            <span className="hidden sm:inline">New chat</span>
          </button>
          <ThemeToggle compact />
          <button className="chat-button sm:px-3" aria-label="Switch customer" title="Switch customer" onClick={() => void fetch("/api/session", { method: "DELETE" }).then(() => router.push("/"))} type="button">
            <ArrowLeftRight aria-hidden="true" size={17} />
            <span className="hidden sm:inline">Switch customer</span>
          </button>
          <Sheet>
            <SheetTrigger asChild>
              <button className="chat-button lg:hidden" type="button" aria-label="Account">
                <UserRound aria-hidden="true" size={19} />
              </button>
            </SheetTrigger>
            <SheetContent className="fixed inset-y-0 right-0 z-[71] w-[min(24rem,94vw)] bg-card text-foreground shadow-xl motion-safe:duration-200 motion-safe:data-[state=open]:animate-in motion-safe:data-[state=open]:slide-in-from-right-4">
              <SheetTitle className="sr-only">Account details</SheetTitle>
              <SheetDescription className="sr-only">Cards and recent transactions</SheetDescription>
              <SheetClose className="chat-button absolute top-4 right-3 z-20 bg-card" aria-label="Close account">
                <X aria-hidden="true" size={18} />
              </SheetClose>
              {accountPanel}
            </SheetContent>
          </Sheet>
        </div>
      </AppHeader>
      <div className="flex min-h-0 flex-1">
        <section className={`flex min-h-0 min-w-0 flex-1 flex-col ${empty ? "welcome-pane justify-center" : ""}`} aria-label="Support chat">
          {empty ? (
            <Welcome account={account} onSend={sendMessage} />
          ) : (
            <MessageScroller
              confirmation={chat.confirmation}
              confirmationCard={chat.confirmation?.action === "block_card"
                ? account?.cards.find((card) => card.id === chat.confirmation?.args.card_id)
                : undefined}
              messages={chat.messages}
              onDecision={resumeConfirmation}
              onRetry={retryFailedTurn}
              onNewChat={startNewChat}
              toolStatus={chat.toolStatus}
              waitingForFirstToken={showWaiting}
              streaming={chat.phase === "streaming" || chat.phase === "resuming"}
            />
          )}
          <ChatComposer
            busy={busy}
            draft={draft}
            onDraftChange={setDraft}
            onResize={resizeComposer}
            onSend={sendMessage}
            onStop={stopReply}
            resuming={chat.phase === "resuming"}
            streaming={chat.phase === "streaming"}
            textareaRef={composer}
          />
        </section>
        <div className="hidden min-h-0 w-[clamp(21rem,26vw,24rem)] flex-none border-l border-border bg-card lg:block">
          {accountPanel}
        </div>
      </div>
      <Dialog.Root open={leaveDialogOpen} onOpenChange={setLeaveDialogOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[100] bg-black/45" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-[101] w-[min(calc(100vw-2rem),26rem)] -translate-x-1/2 -translate-y-1/2 rounded-2xl border border-border bg-card p-6 text-foreground">
            <Dialog.Title className="text-base font-semibold">Leave this request unconfirmed?</Dialog.Title>
            <Dialog.Description className="mb-5 mt-2 text-sm text-muted-foreground">
              The requested action won’t be approved. You can start a new chat now.
            </Dialog.Description>
            <div className="flex justify-end gap-2">
              <Dialog.Close asChild>
                <button className="inline-flex min-h-10 items-center justify-center rounded-md border border-input px-3 text-sm font-medium text-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" type="button">Stay in chat</button>
              </Dialog.Close>
              <button className="inline-flex min-h-10 items-center justify-center rounded-md border border-primary bg-primary px-3 text-sm font-medium text-primary-foreground focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" onClick={leaveUnconfirmed} type="button">
                Leave unconfirmed
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </main>
  );
}
