
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from qorvex_core.app.providers.manager import ProviderManager
from qorvex_core.app.database.repository import ConversationRepository
from qorvex_core.app.providers.types import Message

logger = logging.getLogger("qorvex.api")


# ==========================================
# CORE SERVICES
# ==========================================

provider_manager = ProviderManager()
conversation_repository = ConversationRepository()


# ==========================================
# APPLICATION LIFECYCLE
# ==========================================

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        provider_manager.close()


app = FastAPI(
    title="QORVEX API",
    description="Central API for the QORVEX AI ecosystem",
    version="0.3.0",
    lifespan=lifespan
)


# ==========================================
# CORS CONFIGURATION
# ==========================================

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5174",
        "http://127.0.0.1:5174"
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


# ==========================================
# REQUEST AND RESPONSE MODELS
# ==========================================

class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=10000)
    provider: str = Field(min_length=1)
    conversation_id: str | None = None


class ChatResponse(BaseModel):
    provider: str
    response: str
    conversation_id: str


class ConversationCreateRequest(BaseModel):
    title: str = Field(
        default="New Conversation",
        min_length=1,
        max_length=200
    )


class ConversationRenameRequest(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=200
    )


# ==========================================
# HEALTH AND PROVIDERS
# ==========================================

@app.get("/api/health")
def health_check():
    return {
        "status": "online",
        "application": "QORVEX API",
        "version": "0.3.0"
    }


@app.get("/api/providers")
def list_providers():
    return {
        "providers": provider_manager.list_providers()
    }


# ==========================================
# CONVERSATION MANAGEMENT
# ==========================================

@app.post("/api/conversations")
def create_conversation(request: ConversationCreateRequest):
    try:
        conversation = conversation_repository.create_conversation(
            request.title.strip()
        )

        if not conversation:
            raise HTTPException(
                status_code=500,
                detail="Failed to create conversation."
            )

        return conversation

    except HTTPException:
        raise

    except Exception:
        logger.exception("Conversation creation failed")
        raise HTTPException(
            status_code=500,
            detail="Conversation creation failed."
        )


@app.get("/api/conversations")
def list_conversations():
    try:
        return {
            "conversations": conversation_repository.list_conversations()
        }

    except Exception:
        logger.exception("Failed to retrieve conversations")
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve conversations."
        )


@app.get("/api/conversations/{conversation_id}")
def get_conversation(conversation_id: str):
    try:
        conversation = conversation_repository.get_conversation(
            conversation_id
        )

        if not conversation:
            raise HTTPException(
                status_code=404,
                detail="Conversation not found."
            )

        messages = conversation_repository.list_messages(
            conversation_id
        )

        return {
            "conversation": conversation,
            "messages": messages
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception("Failed to retrieve conversation %s", conversation_id)
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve conversation."
        )


@app.patch("/api/conversations/{conversation_id}")
def rename_conversation(
    conversation_id: str,
    request: ConversationRenameRequest
):
    try:
        conversation = conversation_repository.rename_conversation(
            conversation_id,
            request.title
        )

        if not conversation:
            raise HTTPException(
                status_code=404,
                detail="Conversation not found."
            )

        return conversation

    except ValueError as error:
        raise HTTPException(
            status_code=400,
            detail=str(error)
        )

    except HTTPException:
        raise

    except Exception:
        logger.exception("Failed to rename conversation %s", conversation_id)
        raise HTTPException(
            status_code=500,
            detail="Failed to rename conversation."
        )


@app.delete("/api/conversations/{conversation_id}")
def delete_conversation(conversation_id: str):
    try:
        deleted = conversation_repository.delete_conversation(
            conversation_id
        )

        if not deleted:
            raise HTTPException(
                status_code=404,
                detail="Conversation not found."
            )

        return {
            "message": "Conversation deleted successfully.",
            "conversation_id": conversation_id
        }

    except HTTPException:
        raise

    except Exception:
        logger.exception("Failed to delete conversation %s", conversation_id)
        raise HTTPException(
            status_code=500,
            detail="Failed to delete conversation."
        )


# ==========================================
# AI CHAT WITH PERSISTENCE
# ==========================================

@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):

    message = request.message.strip()
    provider_name = request.provider.strip().lower()

    if not message:
        raise HTTPException(
            status_code=400,
            detail="Message cannot be empty."
        )

    if not provider_name:
        raise HTTPException(
            status_code=400,
            detail="Provider cannot be empty."
        )

    if provider_name not in provider_manager.list_providers():
        raise HTTPException(
            status_code=404,
            detail=f"Provider '{provider_name}' is not registered."
        )

    try:
        # Use an existing conversation or create a new one.
        if request.conversation_id:
            conversation = conversation_repository.get_conversation(
                request.conversation_id
            )

            if not conversation:
                raise HTTPException(
                    status_code=404,
                    detail="Conversation not found."
                )

            conversation_id = request.conversation_id

        else:
            title = message[:60].strip()

            if len(message) > 60:
                title += "..."

            conversation = conversation_repository.create_conversation(
                title
            )

            if not conversation:
                raise RuntimeError(
                    "Failed to create conversation."
                )

            conversation_id = conversation["id"]

        # Save the user's message.
        conversation_repository.add_message(
            conversation_id=conversation_id,
            role="user",
            content=message,
            provider=provider_name
        )

        # Retrieve full conversation history from database.
        history = conversation_repository.list_messages(conversation_id)

        # Build messages array for provider (QORVEX owns the conversation history).
        # Convert database messages to provider message format.
        messages: list[Message] = [
            {"role": msg["role"], "content": msg["content"]}
            for msg in history
        ]

        # Use the QORVEX conversation ID as the provider session ID.
        session_id = f"qorvex-{conversation_id}"

        # Generate the AI response through the persistent SDK.
        result = await run_in_threadpool(
            provider_manager.generate,
            provider_name,
            message,  # kept for backward compatibility
            messages,
            session_id,
        )

        # Extract content from provider response.
        response = result["content"]

        # Save the AI response.
        conversation_repository.add_message(
            conversation_id=conversation_id,
            role="assistant",
            content=response,
            provider=provider_name
        )

        return ChatResponse(
            provider=provider_name,
            response=response,
            conversation_id=conversation_id
        )

    except HTTPException:
        raise

    except ValueError as error:
        raise HTTPException(
            status_code=404,
            detail=str(error)
        )

    except RuntimeError:
        logger.exception("AI provider request failed for provider %s", provider_name)
        raise HTTPException(
            status_code=502,
            detail="AI provider request failed."
        )

    except Exception:
        logger.exception("Chat operation failed for provider %s", provider_name)
        raise HTTPException(
            status_code=500,
            detail="Chat operation failed."
        )
