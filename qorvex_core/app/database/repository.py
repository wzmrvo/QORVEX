
from datetime import datetime, timezone

from .client import supabase


class ConversationRepository:
    """Manages persistent conversations and messages in Supabase."""

    def __init__(self, client=supabase):
        self.client = client

    # CONVERSATIONS

    def create_conversation(self, title="New Conversation"):
        result = (
            self.client.table("conversations")
            .insert({"title": title})
            .execute()
        )

        return result.data[0] if result.data else None

    def list_conversations(self):
        result = (
            self.client.table("conversations")
            .select("*")
            .order("updated_at", desc=True)
            .execute()
        )

        return result.data or []

    def get_conversation(self, conversation_id):
        result = (
            self.client.table("conversations")
            .select("*")
            .eq("id", conversation_id)
            .limit(1)
            .execute()
        )

        return result.data[0] if result.data else None

    def rename_conversation(self, conversation_id, title):
        title = title.strip()

        if not title:
            raise ValueError("Conversation title cannot be empty.")

        result = (
            self.client.table("conversations")
            .update({
                "title": title,
                "updated_at": datetime.now(timezone.utc).isoformat()
            })
            .eq("id", conversation_id)
            .execute()
        )

        return result.data[0] if result.data else None

    def delete_conversation(self, conversation_id):
        conversation = self.get_conversation(conversation_id)

        if not conversation:
            return False

        (
            self.client.table("conversations")
            .delete()
            .eq("id", conversation_id)
            .execute()
        )

        return True

    # MESSAGES

    def add_message(
        self,
        conversation_id,
        role,
        content,
        provider=None
    ):
        if role not in ("user", "assistant"):
            raise ValueError("Invalid message role.")

        if not content or not content.strip():
            raise ValueError("Message content cannot be empty.")

        if not self.get_conversation(conversation_id):
            raise ValueError("Conversation not found.")

        result = (
            self.client.table("messages")
            .insert({
                "conversation_id": conversation_id,
                "role": role,
                "content": content,
                "provider": provider
            })
            .execute()
        )

        self.client.table("conversations").update({
            "updated_at": datetime.now(timezone.utc).isoformat()
        }).eq("id", conversation_id).execute()

        return result.data[0] if result.data else None

    def list_messages(self, conversation_id):
        result = (
            self.client.table("messages")
            .select("*")
            .eq("conversation_id", conversation_id)
            .order("created_at", desc=False)
            .execute()
        )

        return result.data or []

    def delete_messages_from(self, conversation_id: str, message_id: str) -> list[str]:
        """Delete `message_id` and every subsequent message in `conversation_id`."""
        messages = self.list_messages(conversation_id)
        target_idx = next(
            (idx for idx, m in enumerate(messages) if m.get("id") == message_id),
            None,
        )
        if target_idx is None:
            return []
        to_delete = [str(m["id"]) for m in messages[target_idx:] if m.get("id")]
        if not to_delete:
            return []
        (
            self.client.table("messages")
            .delete()
            .eq("conversation_id", conversation_id)
            .in_("id", to_delete)
            .execute()
        )
        return to_delete
