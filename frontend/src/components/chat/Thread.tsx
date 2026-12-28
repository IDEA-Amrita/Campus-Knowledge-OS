import { Answer } from "@/components/chat/Answer";
import type { Conversation } from "@/lib/useConversation";
import type { Citation } from "@/types/api";

interface Props {
  chat: Pick<Conversation, "messages" | "busy" | "writing" | "status">;
  onOpen: (citation: Citation) => void;
  onAsk: (question: string) => void;
}

/** The messages of a conversation and the answer that is being written. */
export function Thread({ chat: { messages, busy, writing, status }, onOpen, onAsk }: Props) {
  return (
    <>
      {messages.map((message, index) =>
        message.role === "user" ? (
          <p
            key={message.id}
            data-mine
            className="rise ml-auto w-fit scroll-mt-4 max-w-[85%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-hover px-4 py-2.5 text-[15.5px] leading-relaxed [overflow-wrap:anywhere]"
          >
            {message.content}
          </p>
        ) : (
          <Answer
            key={message.id}
            text={message.content}
            evidence={message.evidence}
            onOpen={onOpen}
            onAsk={index === messages.length - 1 && !busy ? onAsk : undefined}
          />
        ),
      )}
      {busy &&
        (writing ? (
          <Answer text={writing} evidence={null} onOpen={onOpen} />
        ) : (
          <p className="working w-fit text-[15px]">{status}</p>
        ))}
    </>
  );
}
