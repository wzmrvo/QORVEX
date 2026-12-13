export type NavSection = "chat" | "models" | "knowledge" | "workspace";

export type ApiStatus = "Checking" | "Online" | "Offline";

export type Conversation = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  provider?: string;
};

export type ConversationDetail = {
  conversation: Conversation;
  messages: ChatMessage[];
};

export type NoticeState = {
  tone: "info" | "error" | "success";
  text: string;
} | null;
