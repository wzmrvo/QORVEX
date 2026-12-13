# QORVEX Free-Tier HTTPS Deployment & Beta Trial Guide

## 1. Hosting Architecture (₱0 Starter Tier)
- **Frontend (`studio-ui/`)**: Vercel (Free Hobby tier, automatic HTTPS, SPA routing via `studio-ui/vercel.json`).
- **Backend (`backend/main.py`)**: Render Free Web Service (`render.yaml`) or Docker container (`Dockerfile`).
  - *Free-tier caveat*: Render Free instances spin down after inactivity (cold start ~30–50s) and have ephemeral local disk (use Supabase Storage or upgrade disk for durable file persistence across container restarts).
- **Database & Auth**: Supabase PostgreSQL + Supabase Auth (apply `supabase/migrations/001_qorvex_core_schema.sql` in Supabase SQL Editor).

## 2. Deployment Steps
1. **Apply Database Migration**:
   - Open your Supabase Dashboard -> SQL Editor -> paste and run `supabase/migrations/001_qorvex_core_schema.sql`.
   - Enable email/password auth and verify confirmation email settings in Supabase Auth.
2. **Deploy Backend (`qorvex-api`)**:
   - Push this Git repository to a private GitHub repository.
   - In Render: New Blueprint (using `render.yaml`) or New Web Service -> Python -> `pip install -r requirements.txt` -> `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`.
   - Set environment variables server-side ONLY:
     - `SUPABASE_URL`
     - `SUPABASE_KEY`
     - `QORVEX_CORS_ORIGINS=https://<your-vercel-domain>.vercel.app`
     - Optional AI provider keys: `GEMINI_API_KEY` (free tier available), `OPENAI_API_KEY` (paid), `ANTHROPIC_API_KEY` (paid).
   - Verify `https://<your-render-domain>.onrender.com/api/health` and `/api/ready`.
3. **Deploy Frontend (`studio-ui`)**:
   - In Vercel: Import repository with Root Directory `studio-ui`.
   - Build command: `npm run build`, Output directory: `dist`.
   - Set environment variable: `VITE_API_URL=https://<your-render-domain>.onrender.com`.
4. **Trial User Onboarding**:
   - Share your `https://<your-vercel-domain>.vercel.app` URL with beta testers.
   - Testers register via Email + Password, confirm email if enabled, and can test Chat, Document Intelligence, Shared Memory, and Settings.
   - Paid AI requests remain blocked by default (`allow_paid_requests=False`) unless explicitly enabled.
