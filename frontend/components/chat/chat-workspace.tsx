"use client";

import { ArrowLeftRight, Plus, UserRound } from "lucide-react";
import * as Dialog from "@radix-ui/react-dialog";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { AccountPanel } from "@/components/account/account-panel";
import { ChatComposer } from "@/components/chat/chat-composer";
import { MessageScroller } from "@/components/chat/message-scroller";
import { ThemeToggle } from "@/components/theme-toggle";
import { Sheet, SheetContent, SheetDescription, SheetTitle, SheetTrigger } from "@/components/ui/sheet";
import { chatReducer, initialChatState, type RetryKind } from "@/lib/chat-reducer";
import { maskUserText } from "@/lib/chat-format";
import { parseSSEStream, retryWaitMessage } from "@/lib/sse";
import { meResponseSchema, type MeResponse } from "@/lib/schemas";

const suggestions = [
  "Show my recent transactions",
  "Is my card active?",
  "What is the card blocking policy?",
  "Block my card",
];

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
    setAccountLoading(true);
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
        dispatch({
          type: "stream_failed",
          message: duringResume ? "We couldn’t confirm the result." : "The reply stopped.",
          retryKind: duringResume ? "resume" : "message",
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
    requestLock.current = true;
    if (retryAssistantId) {
      dispatch({ type: "retry_turn", assistantId: retryAssistantId });
    } else {
      dispatch({ type: "start_turn", message: trimmed, displayMessage: maskUserText(trimmed) });
    }
    setDraft("");
    if (composer.current) composer.current.style.height = "auto";

    const controller = new AbortController();
    abortController.current = controller;
    try {
      const response = await fetch("/api/chat/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ thread_id: chat.threadId ?? undefined, message: trimmed }),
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
  }

  async function resumeConfirmation(approved: boolean, retry = false) {
    const waiting = chat.phase === "awaiting_confirmation" && chat.confirmation?.status === "waiting";
    const retrying = retry && chat.phase === "idle" && chat.confirmation?.status === "failed" && chat.resumeDecision === approved;
    if ((!waiting && !retrying) || !chat.threadId || requestLock.current) return;
    requestLock.current = true;
    dispatch({ type: "begin_resume", approved });
    const controller = new AbortController();
    abortController.current = controller;
    try {
      const response = await fetch("/api/chat/resume", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "text/event-stream" },
        body: JSON.stringify({ thread_id: chat.threadId, approved }),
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
  const firstName = account?.name.trim().split(/\s+/)[0];

  return (
    <main className="flex h-dvh min-h-0 flex-col overflow-hidden">
      <header className="flex h-14 shrink-0 items-center justify-between border-b border-border bg-card px-5 max-[540px]:px-3">
        <div className="flex items-center gap-3 text-sm font-semibold max-[540px]:gap-2">
          <span className="grid size-7 place-items-center rounded-md bg-primary text-[15px] text-primary-foreground" aria-hidden="true">D</span>
          <span>DemoPay support</span>
          <span className="rounded-full border border-border px-2 py-0.5 text-xs font-medium text-muted-foreground max-[540px]:hidden">Demo</span>
        </div>
        <div className="flex items-center gap-3 max-[540px]:gap-1">
          <ThemeToggle />
          <button className="inline-flex min-h-10 items-center gap-2 rounded-md border border-input px-3 text-sm font-medium text-foreground hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:opacity-50 max-[540px]:size-10 max-[540px]:justify-center max-[540px]:px-0 [&>svg]:max-[540px]:flex-none [&>span]:max-[540px]:sr-only" disabled={chat.phase === "resuming"} onClick={startNewChat} type="button">
            <Plus aria-hidden="true" size={16} />
            <span>New chat</span>
          </button>
          <button className="inline-flex min-h-10 items-center gap-2 rounded-md px-3 text-sm font-medium text-foreground hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary max-[540px]:size-10 max-[540px]:justify-center max-[540px]:px-0 [&>svg]:max-[540px]:flex-none [&>span]:max-[540px]:sr-only" onClick={() => void fetch("/api/session", { method: "DELETE" }).then(() => router.push("/"))} type="button">
            <ArrowLeftRight aria-hidden="true" size={16} />
            <span>Switch customer</span>
          </button>
          <Sheet>
            <SheetTrigger asChild>
              <button className="inline-flex min-h-10 items-center gap-2 rounded-md px-3 text-sm font-medium text-foreground hover:bg-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary lg:hidden max-[540px]:size-10 max-[540px]:justify-center max-[540px]:px-0 [&>svg]:max-[540px]:flex-none [&>span]:max-[540px]:sr-only" type="button">
                <UserRound aria-hidden="true" size={17} />
                <span>Account</span>
              </button>
            </SheetTrigger>
            <SheetContent className="fixed inset-y-0 right-0 z-[71] w-[min(24rem,92vw)] border-l border-border bg-card text-foreground duration-200 data-[state=open]:animate-in data-[state=open]:slide-in-from-right-4" side="right">
              <SheetTitle className="sr-only">Account details</SheetTitle>
              <SheetDescription className="sr-only">Cards and recent transactions</SheetDescription>
              <AccountPanel account={account} loading={accountLoading} error={accountError} onRetry={retryAccount} />
            </SheetContent>
          </Sheet>
        </div>
      </header>
      <div className="flex min-h-0 flex-1">
        <section className="flex min-h-0 min-w-0 flex-1 justify-center overflow-hidden" aria-label="Support chat">
          <div className={`mx-auto grid min-h-0 w-full max-w-3xl flex-1 transition-[grid-template-rows] duration-200 motion-reduce:transition-none ${empty ? "grid-rows-[minmax(0,1fr)_auto_auto_auto_minmax(0,1fr)]" : "grid-rows-[minmax(0,1fr)_auto]"}`}>
            {empty ? (
              <div aria-hidden="true" className="min-h-0" key="empty-top-space" />
            ) : (
              <MessageScroller
                confirmation={chat.confirmation}
                key="messages"
                messages={chat.messages}
                onDecision={(approved) => void resumeConfirmation(approved)}
                onRetry={(assistantId, retryKind) => retryFailedTurn(assistantId, retryKind)}
                onNewChat={startNewChat}
                toolStatus={chat.toolStatus}
                waitingForFirstToken={showWaiting}
              />
            )}
            {empty && (
              <div className="px-4 text-center" key="empty-greeting">
                <h1 className="text-xl font-semibold leading-7">
                  How can I help with your account{firstName ? `, ${firstName}` : ""}?
                </h1>
              </div>
            )}
            <ChatComposer
              busy={busy}
              draft={draft}
              key="composer"
              onDraftChange={setDraft}
              onResize={resizeComposer}
              onSend={(message) => void sendMessage(message)}
              onStop={stopReply}
              resuming={chat.phase === "resuming"}
              streaming={chat.phase === "streaming"}
              textareaRef={composer}
            />
            {empty && (
              <div className="flex flex-wrap justify-center gap-2 px-4 py-3" key="empty-suggestions">
                {suggestions.map((suggestion) => (
                  <button className="rounded-full border border-border bg-card px-3 py-2 text-left text-[13px] font-medium text-foreground transition-colors duration-150 hover:border-primary hover:bg-accent focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary" key={suggestion} onClick={() => void sendMessage(suggestion)} type="button">
                    {suggestion}
                  </button>
                ))}
              </div>
            )}
            {empty && <div aria-hidden="true" className="min-h-0" key="empty-bottom-space" />}
          </div>
        </section>
        <div className="hidden min-h-0 w-[340px] flex-none overflow-hidden border-l border-border bg-card lg:block">
          <AccountPanel account={account} loading={accountLoading} error={accountError} onRetry={retryAccount} />
        </div>
      </div>
      <Dialog.Root open={leaveDialogOpen} onOpenChange={setLeaveDialogOpen}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[100] bg-[#0f1524]/[0.48]" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-[101] w-[min(calc(100vw-2rem),26rem)] -translate-x-1/2 -translate-y-1/2 rounded-[10px] border border-border bg-card p-5 text-foreground">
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
