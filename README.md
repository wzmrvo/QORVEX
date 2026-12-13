# QORVEX

Unified multi-AI chatbot, centralized Obsidian knowledge ecosystem, and autonomous development environment.

## Current Baseline (Checkpoint 1)

- FastAPI backend (`backend/main.py`) with CORS allow-lists and sanitized error handling
- React + TypeScript frontend (`studio-ui`)
- Supabase PostgreSQL persistence (`conversations`, `messages`)
- Shared Obsidian knowledge workspace (`00 - Core` through `07 - Resources`)
- Target official AI providers: **OpenAI**, **Anthropic Claude**, and **Google Gemini** (legacy DeepSeek / FreeLLMAPI retired from active runtime)

## Run Offline Tests

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
