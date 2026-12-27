import { ApiError, request } from "@/lib/api";
import type { ChatResponse } from "@/types/api";

export const CHATS_CHANGED = "campus-os.chats-changed";

interface Handlers {
  onStatus: (text: string) => void;
  onToken: (text: string) => void;
}

interface Position {
  latitude: number;
  longitude: number;
  accuracy: number;
}

// Long enough to read the browser's question and to find the position.
const LOCATING_MS = 30_000;

const canLocate = () => window.isSecureContext && "geolocation" in navigator;

/** Where the device is, or null when the reader says no or it can't be found. */
function locate(signal: AbortSignal): Promise<Position | null> {
  return new Promise((resolve) => {
    const none = () => resolve(null);
    // The browser's own limit doesn't run while its question is open.
    const timer = setTimeout(none, LOCATING_MS);
    signal.addEventListener("abort", none, { once: true });
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        clearTimeout(timer);
        resolve({ latitude: coords.latitude, longitude: coords.longitude, accuracy: coords.accuracy });
      },
      () => {
        clearTimeout(timer);
        resolve(null);
      },
      { enableHighAccuracy: true, timeout: 12_000, maximumAge: 20_000 },
    );
  });
}

/** Asks a question and follows the answer while it is written. The location is read only when the question needs it. */
export async function ask(
  message: string,
  conversationId: string | null,
  handlers: Handlers,
  signal: AbortSignal,
): Promise<ChatResponse> {
  const first = await send({ message, conversation_id: conversationId, can_locate: canLocate() }, handlers, signal);
  if (first) return first;
  handlers.onStatus("Finding where you are");
  const position = await locate(signal);
  signal.throwIfAborted();
  const second = await send({ message, conversation_id: conversationId, position }, handlers, signal);
  if (!second) throw new ApiError(500, "Something went wrong. Try again.");
  return second;
}

/** One request. Null means that the answer depends on where the reader is. */
async function send(
  body: { message: string; conversation_id: string | null; can_locate?: boolean; position?: Position | null },
  { onStatus, onToken }: Handlers,
  signal: AbortSignal,
): Promise<ChatResponse | null> {
  const response = await request("/chat", {
    method: "POST",
    headers: { Accept: "text/event-stream" },
    body: JSON.stringify(body),
    signal,
  });
  const lost = () => new ApiError(0, "The connection was lost before the answer was finished.");
  if (!response.body) throw lost();
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let waiting = "";
  for (;;) {
    const { done, value } = await reader.read().catch((error: unknown) => {
      throw signal.aborted ? error : lost();
    });
    if (done) throw lost();
    waiting += value;
    const events = waiting.split("\n\n");
    waiting = events.pop() ?? "";
    for (const written of events) {
      const [, kind, data = "{}"] = /^event: (\w+)\ndata: (.*)$/s.exec(written) ?? [];
      if (!kind) continue;
      const event = JSON.parse(data);
      if (kind === "locate") return null;
      if (kind === "status") onStatus(event.text);
      if (kind === "token") onToken(event.text);
      if (kind === "error") throw new ApiError(503, event.message);
      if (kind === "done") return event;
    }
  }
}
