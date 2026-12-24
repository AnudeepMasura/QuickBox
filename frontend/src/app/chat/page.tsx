import { ChatRoom } from "@/components/chat/chat-room";

// Static: the link's token is in the URL fragment, which only the browser sees.
// Everything per-customer is fetched by ChatRoom through /api/chat.
export default function ChatPage() {
  return <ChatRoom />;
}
