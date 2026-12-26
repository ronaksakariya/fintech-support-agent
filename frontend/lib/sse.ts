import { EventSourceParserStream } from "eventsource-parser/stream";
import { chatEventSchema, type ChatEvent } from "@/lib/schemas";

export async function* parseSSEStream(body: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
  const events = body
    .pipeThrough(new TextDecoderStream() as unknown as ReadableWritablePair<string, Uint8Array>)
    .pipeThrough(new EventSourceParserStream({ onError: "terminate" }));
  const reader = events.getReader();
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) return;
      const parsedJson: unknown = JSON.parse(value.data);
      const parsedEvent = chatEventSchema.safeParse({ event: value.event, data: parsedJson });
      if (!parsedEvent.success) throw new Error("The support service sent an invalid chat event.");
      yield parsedEvent.data;
    }
  } finally {
    reader.releaseLock();
  }
}

export function retryWaitMessage(header: string | null): string {
  if (!header) return "Wait a minute and try again.";
  const seconds = Number(header);
  if (Number.isFinite(seconds) && seconds > 0) {
    const rounded = Math.ceil(seconds);
    return `Wait ${rounded} ${rounded === 1 ? "second" : "seconds"} and try again.`;
  }
  const retryAt = Date.parse(header);
  if (Number.isFinite(retryAt)) {
    const secondsLeft = Math.max(1, Math.ceil((retryAt - Date.now()) / 1000));
    return `Wait ${secondsLeft} ${secondsLeft === 1 ? "second" : "seconds"} and try again.`;
  }
  return "Wait a minute and try again.";
}
