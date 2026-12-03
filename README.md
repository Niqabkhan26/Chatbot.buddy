# Buddy — Personal AI Assistant

Buddy is a self-hosted, mobile-first personal AI chat assistant (installable as a PWA on Windows, Android, and iPhone) built with FastAPI, SQLite, plain HTML/CSS/JavaScript, and the OpenAI-compatible Python SDK.

## Features
- **Streaming Chat & Controls**: Real-time SSE replies, Stop button, typing dots, auto-generated chat titles, rolling conversation summarization, regenerate, and edit-last-message.
- **Rich UI & Accessibility**: Responsive desktop sidebar & mobile drawer (`360px`+), Markdown, GFM tables, syntax-highlighted code blocks with Copy buttons, KaTeX math rendering, light/dark/auto theme, and Urdu/Arabic RTL support.
- **Smart Tools & Uploads**: Model-triggered web search (`ddgs` with instant fallbacks, or optional Tavily) with clickable sources, photo uploads (vision), document Q&A (`PDF`, `TXT`, `MD`, `CSV`, `DOCX`), voice input & spoken replies, long-term SQLite memory manager, and Markdown / PDF export.
- **Multi-User Auth & Privacy Isolation**: Sign in with **Google**, **Email + Password**, **Owner password** (`APP_PASSWORD`), or 1-click **Continue as Guest** — every `user_id` gets completely isolated chats, uploaded images, memories, and settings.
- **Dual Database Backend**: Uses local SQLite automatically on Windows, or PostgreSQL (`DATABASE_URL` — e.g. Neon / Supabase free tier) for **\$0 permanent 24/7 cloud hosting** with uploaded images stored inside the database.
- **Provider Flexibility**: Configured via `.env` (`PROVIDER_BASE_URL`, `MODEL_NAME`, `GEMINI_API_KEY`) to switch between Gemini, Groq, OpenRouter, or Claude without editing code.

---

## 1. Run Locally on Windows

1. **Prerequisites**: Python 3.11+ installed on Windows.
2. **Clone / open the project folder**:
   ```powershell
   cd c:\Users\DARK-SHADOW\Desktop\Chatbot.buddy
   ```
3. **Install dependencies** (recommended inside a virtual environment):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
4. **Configure `.env`**:
   Copy `.env.example` to `.env` and fill in your values:
   ```env
   PROVIDER_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
   MODEL_NAME=gemini-3.5-flash-lite
   GEMINI_API_KEY=your-real-api-key
   APP_PASSWORD=your-strong-login-password
   SECRET_KEY=a-long-random-secret-string
   COOKIE_SECURE=false
   ```
   > **Switching providers later**: Update `PROVIDER_BASE_URL`, `MODEL_NAME`, and `GEMINI_API_KEY` (or `API_KEY`) in `.env` — e.g. Groq (`https://api.groq.com/openai/v1`), OpenRouter (`https://openrouter.ai/api/v1`), or Claude (`https://api.anthropic.com/v1/`).
5. **Start Buddy**:
   ```powershell
   python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
6. Open **http://127.0.0.1:8000** in Chrome or Edge and sign in with `APP_PASSWORD`.

---

## 2. Open Buddy on Your Phone Over the Same Wi-Fi

1. **Bind Uvicorn to all network interfaces** (`0.0.0.0`):
   ```powershell
   cd c:\Users\DARK-SHADOW\Desktop\Chatbot.buddy
   python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```
2. **Find your PC's Wi-Fi IPv4 address**:
   ```powershell
   ipconfig
   ```
   Look under **Wireless LAN adapter Wi-Fi → IPv4 Address** (for example `192.168.18.30`).
3. **Allow port `8000` in Windows Defender Firewall** (run once in an **Administrator PowerShell**):
   ```powershell
   New-NetFirewallRule -DisplayName "Buddy Port 8000" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow -Profile Private
   ```
   If Windows previously created a `Block` rule for `python.exe`, remove it (because Block rules override Allow rules):
   ```powershell
   Get-NetFirewallRule -Action Block -Enabled True | Where-Object { $_.DisplayName -match 'python' } | Remove-NetFirewallRule
   ```
   *(Make sure your PC and phone are on the same non-Guest Wi-Fi network; Guest Wi-Fi networks often isolate devices from each other.)*
4. On your phone's browser (Chrome on Android, Safari on iPhone), open:
   ```text
   http://<YOUR-PC-IPV4>:8000
   ```

---

## 3. Deploy Online for Free 24/7 (Render Free + Neon Free Postgres)

Render's **Free** Web Service wipes local files when restarting, so pairing it with a **free Neon (or Supabase) PostgreSQL database** via `DATABASE_URL` saves every user's account, chat history, memories, and uploaded images permanently for **\$0** (no paid disk needed!).

1. **Create a Free PostgreSQL Database (Neon)**:
   - Sign up free at https://neon.tech and create a project.
   - Copy the Postgres connection string (`postgresql://...sslmode=require`) — this is your `DATABASE_URL`.
2. **Push your code to GitHub / GitLab** (verify `.gitignore` is active so `.env`, `buddy.db`, and `data/` are **not** committed).
3. **Create a Free Web Service on Render**:
   - In the Render Dashboard, click **New + → Web Service** and connect your repository.
   - **Runtime**: Choose **Docker** (uses the included `Dockerfile`) — *or* choose **Python 3** with Build Command `pip install -r requirements.txt` and Start Command `uvicorn app.main:app --host 0.0.0.0 --port $PORT`.
   - **Instance Type**: Choose **Free** (`\$0/month`). *(Or if you prefer local SQLite on a paid Starter plan, attach a Persistent Disk at `/data` and omit `DATABASE_URL`.)*
4. **Set Environment Variables** in Render (**Environment** tab):
   | Variable | Value |
   | --- | --- |
   | `GEMINI_API_KEY` | Your Gemini (or provider) API key |
   | `PROVIDER_BASE_URL` | `https://generativelanguage.googleapis.com/v1beta/openai/` |
   | `MODEL_NAME` | `gemini-3.5-flash-lite` |
   | `APP_PASSWORD` | Your private **owner** password |
   | `SECRET_KEY` | A long random secret (e.g., 32+ random characters) |
   | `DATABASE_URL` | Your Neon/Supabase Postgres connection string |
   | `COOKIE_SECURE` | `true` |
   | `ALLOW_GUESTS` | `true` (`false` to require account registration) |
   | `INVITE_CODE` | *(Optional)* Require a code to create email/username accounts |
   | `GOOGLE_CLIENT_ID` | *(Optional)* Google OAuth 2.0 Web Client ID for **Continue with Google** |
   | `GOOGLE_CLIENT_SECRET` | *(Optional)* Google OAuth 2.0 Web Client Secret |
   | `TAVILY_API_KEY` | *(Optional)* Tavily key if you prefer Tavily over DuckDuckGo |
5. ***(Optional, Free)* Enable "Continue with Google"**:
   - Open Google Cloud Console → **APIs & Services → Credentials → Create Credentials → OAuth client ID** (**Web application**).
   - Add **Authorized redirect URIs**:
     - `https://<your-app>.onrender.com/api/auth/google/callback`
     - `http://127.0.0.1:8000/api/auth/google/callback` *(for local testing)*
   - Paste `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` into your Render Environment variables (or `.env` locally). Buddy shows the Google button automatically once both are set.
6. **Deploy & Verify**:
   - Render builds the container and runs health checks against `/api/health`.
   - Open `https://<your-app>.onrender.com`: anyone can sign in with **Google**, **Email**, or **Continue as Guest** with private chat history, while you sign in as **owner** using `APP_PASSWORD`.

*(Deploying on **Railway** follows the same steps: deploy from GitHub using the `Dockerfile` and set the same environment variables.)*

---

## 4. Install the PWA on Windows and Phone

> **Important**: Browsers require **HTTPS** (such as your Render deployment) or `localhost` for full standalone PWA installation. Over plain `http://<LAN-IP>:8000` on Wi-Fi, you can still add a home-screen shortcut.

- **Windows (Chrome or Microsoft Edge)**:
  1. Open Buddy (`http://localhost:8000` locally or `https://<your-app>.onrender.com`).
  2. Click the **Install** icon in the right side of the address bar, or click **Install Buddy App** at the bottom of Buddy's sidebar.
- **Android (Chrome)**:
  1. Open your HTTPS Buddy URL in Chrome (or `http://localhost:8000` if forwarded over USB via `adb reverse tcp:8000 tcp:8000`).
  2. Tap **Install Buddy App** in the sidebar, or tap Chrome's **⋮ menu → Add to Home screen / Install app**.
- **iPhone / iPad (Safari)**:
  1. Open your HTTPS Buddy URL in **Safari** (iOS requires Safari for Web App installation).
  2. Tap the **Share** button (`□↑`) → **Add to Home Screen** → **Add**.

---

## Running Automated Tests

```powershell
python -m unittest discover -s tests -v
```
