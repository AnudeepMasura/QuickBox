import { createApiClient } from "@/lib/api/client";
import { CHAT_LINK_HEADER, sendMessage } from "@/lib/chat/backend";
import { readMessageText, sendResponse } from "@/lib/chat/bff";
import { isChatToken } from "@/lib/chat/types";
import { readServerConfig } from "@/lib/config";

export async function POST(request: Request): Promise<Response> {
  const token = request.headers.get(CHAT_LINK_HEADER) ?? "";
  // The link first, as the backend does: a stranger learns nothing from the body.
  if (!isChatToken(token)) return sendResponse({ kind: "not_found" });
  const text = await readMessageText(request);
  if (text === null) return sendResponse({ kind: "invalid" });
  const client = createApiClient({ baseUrl: readServerConfig().backendUrl });
  return sendResponse(await sendMessage(client, token, text));
}
