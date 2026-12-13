import type { ChatMessage, Conversation, ConversationDetail } from "./types";

const rawApiUrl = import.meta.env.VITE_API_URL?.trim();
export const API_URL = (rawApiUrl || "http://127.0.0.1:8000").replace(/\/+$/, "");

type ApiMessageItem = {
  id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string | null;
};

async function parseErrorDetail(response: Response, fallback: string): Promise<string> {
  try {
    const data = await response.json();
    if (typeof data?.detail === "string" && data.detail.trim()) {
      return data.detail;
    }
  } catch {
    // Ignore non-JSON error bodies.
  }
  return fallback;
}

function mapMessages(items: ApiMessageItem[] | undefined): ChatMessage[] {
  return (items || []).map((item) => ({
    id: item.id,
    role: item.role,
    content: item.content,
    provider: item.provider || undefined,
  }));
}

export async function fetchProviders(): Promise<string[]> {
  const response = await fetch(`${API_URL}/api/providers`);
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Could not retrieve providers."));
  }
  const data = await response.json();
  return data.providers || [];
}

export async function fetchConversations(): Promise<Conversation[]> {
  const response = await fetch(`${API_URL}/api/conversations`);
  if (!response.ok) {
    throw new Error(
      await parseErrorDetail(response, "Could not retrieve conversation history.")
    );
  }
  const data = await response.json();
  return data.conversations || [];
}

export async function fetchConversationDetail(
  conversationId: string
): Promise<ConversationDetail> {
  const response = await fetch(`${API_URL}/api/conversations/${conversationId}`);
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Could not open conversation."));
  }
  const data = await response.json();
  return {
    conversation: data.conversation,
    messages: mapMessages(data.messages),
  };
}

export async function renameConversationApi(
  conversationId: string,
  title: string
): Promise<Conversation> {
  const response = await fetch(`${API_URL}/api/conversations/${conversationId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title }),
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Could not rename conversation."));
  }
  return response.json();
}

export async function deleteConversationApi(conversationId: string): Promise<void> {
  const response = await fetch(`${API_URL}/api/conversations/${conversationId}`, {
    method: "DELETE",
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "Could not delete conversation."));
  }
}

export async function sendChatMessage(payload: {
  message: string;
  provider: string;
  conversation_id: string | null;
}): Promise<{ provider: string; response: string; conversation_id: string }> {
  const response = await fetch(`${API_URL}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(await parseErrorDetail(response, "AI request failed."));
  }
  return response.json();
}
