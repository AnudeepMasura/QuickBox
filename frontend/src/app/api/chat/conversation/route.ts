import { createApiClient } from "@/lib/api/client";
import { CHAT_LINK_HEADER, getConversation } from "@/lib/chat/backend";
import { conversationResponse } from "@/lib/chat/bff";
import { readServerConfig } from "@/lib/config";

// The chat page polls this. Reading the request makes it run per request.
export async function GET(request: Request): Promise<Response> {
  const token = request.headers.get(CHAT_LINK_HEADER) ?? "";
  const client = createApiClient({ baseUrl: readServerConfig().backendUrl });
  return conversationResponse(await getConversation(client, token));
}
