# Buddy: Master Prompt

## ROLE
You are a senior full-stack engineer. Build a complete, production-quality
personal AI chat assistant called "Buddy", similar to ChatGPT and Claude.
It must work on Windows (desktop browser) and mobile (phone browser) and be
installable as a PWA on both. Work in phases. After each phase, run and test
it, show me the result, then continue.

## TECH STACK
- Backend: Python 3.11+, FastAPI, SQLite (SQLAlchemy or sqlite3), uvicorn.
- AI provider: Gemini through its OpenAI-compatible endpoint
  (base_url https://generativelanguage.googleapis.com/v1beta/openai/)
  using the openai Python library.
- Frontend: plain HTML, CSS, JavaScript (no heavy framework), mobile-first.
- Make the provider configurable (PROVIDER_BASE_URL, MODEL_NAME in .env) so
  I can switch to Groq, OpenRouter or the Claude API without changing code.
  Check the provider's docs for the current model names; do not guess them.

## SECURITY (non-negotiable)
- All secrets live in the existing .env file: GEMINI_API_KEY, APP_PASSWORD,
  SECRET_KEY, PROVIDER_BASE_URL, MODEL_NAME. Never hardcode or log them.
  Do not overwrite or print my .env file.
- Provide .env.example and a .gitignore that excludes .env and the database.
- Login screen with APP_PASSWORD, secure session cookie, all API routes
  protected, rate limit login attempts.
- Validate and limit input size and uploaded file size.
- Never expose the API key to the browser.

## PHASE 1: CORE CHAT
- Streaming replies (server-sent events), a stop button, typing indicator.
- Conversation memory: send recent messages with each request, and trim or
  summarize older ones when the history gets long.
- Save chats and messages in SQLite: new chat, rename, delete, search chats.
- Auto-generate a short chat title from the first message.
- System prompt: "You are Buddy, a knowledgeable, honest and friendly
  assistant. Answer any topic: coding, study, writing, math, business,
  health, daily life. Think step by step on hard problems. Give clear,
  accurate answers: short for simple questions, detailed for complex ones.
  Reply in the language the user writes in (English, Urdu, Roman Urdu).
  If unsure, say so instead of guessing. Ask a clarifying question when a
  request is ambiguous."
- Settings page: edit the system prompt, choose the model, temperature.

## PHASE 2: UI AND UX
- Responsive layout: sidebar chat list on desktop, slide-out drawer on mobile.
- Works well from 360px width up to large monitors.
- Message bubbles, markdown rendering, syntax-highlighted code blocks with a
  copy button, tables, and math rendering.
- Light and dark mode (follow system, with a manual toggle).
- Copy, regenerate, and edit-last-message actions.
- Enter to send and Shift+Enter for a new line on desktop; send button and
  large tap targets on mobile.
- Auto-scroll with a "jump to latest" button. Handle Urdu/Arabic text with
  correct right-to-left rendering.
- Friendly error messages (rate limit, network down, empty reply) with retry.

## PHASE 3: PWA
- manifest.json, generated app icons, service worker with an offline shell.
- Installable on Windows (Chrome/Edge) and on Android and iPhone.
- Correct mobile viewport and safe-area handling.

## PHASE 4: SMART FEATURES
- Web search tool: use a free search source (DuckDuckGo search or Tavily
  with a key from .env). Let the model decide when to search, and show
  source links under the answer.
- Image upload: send photos to the model for questions and analysis.
- File upload: read PDF, TXT, DOCX and ask questions about them.
- Voice input (browser speech recognition) and optional spoken replies.
- Long-term memory: store facts about me (name, preferences, goals) in
  SQLite, include them in the system prompt, and add a page where I can view,
  edit and delete memories.
- Export a chat as Markdown or PDF.

## PHASE 5: QUALITY
- Clean project structure (app/, static/, tests/), type hints, comments.
- Basic automated tests for auth, chat and database.
- Logging without sensitive data.
- Handle API rate limits with one retry and backoff.

## PHASE 6: DEPLOYMENT
- requirements.txt, Dockerfile, and a README with:
  1. how to run locally on Windows,
  2. how to open it on my phone over the same Wi-Fi,
  3. step-by-step deployment to Render (or Railway) with environment
     variables and a persistent disk for SQLite,
  4. how to install the PWA on Windows and on phone.

## RULES
- Show a plan first and wait for my approval before writing code.
- Ask me before adding any paid service or extra dependency.
- Do not put real keys in any file except .env.
- At the end, give me a checklist of what works, what to test manually,
  and known limitations.
