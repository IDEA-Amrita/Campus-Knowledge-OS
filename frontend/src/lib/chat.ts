import { ApiError, request } from "@/lib/api";
import type { ChatResponse } from "@/types/api";

export const CHATS_CHANGED = "campus-os.chats-changed";

interface Handlers {
  onStatus: (text: string) => void;
  onToken: (text: string) => void;
}

/** Asks a question and follows the answer while it is written. */
export async function ask(
  message: string,
  conversationId: string | null,
  { onStatus, onToken }: Handlers,
  signal: AbortSignal,
): Promise<ChatResponse> {
  const response = await request("/chat", {
    method: "POST",
    headers: { Accept: "text/event-stream" },
    body: JSON.stringify({ message, conversation_id: conversationId }),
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
    for (const event of events) {
      const [, kind, data = "{}"] = /^event: (\w+)\ndata: (.*)$/s.exec(event) ?? [];
      if (!kind) continue;
      const body = JSON.parse(data);
      if (kind === "status") onStatus(body.text);
      if (kind === "token") onToken(body.text);
      if (kind === "error") throw new ApiError(503, body.message);
      if (kind === "done") return body;
    }
  }
}
