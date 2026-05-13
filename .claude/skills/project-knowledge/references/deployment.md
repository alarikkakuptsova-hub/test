# Deployment & Operations

## Purpose
Deployment process, infrastructure, and production operations for AI agents.

---

## Deployment Platform

**Platform:** Local Windows server (on-premise)

**Type:** Python process — run directly or as a Windows Service

**Why this platform:** All components require local execution — Excel COM automation requires a Windows machine with Excel installed; LLM and STT run locally to avoid cloud costs and keep data private.

---

## Access Information

**Server:** Windows workstation/server at the office of ООО «Архпродиз Решения»
- Excel must be installed (any modern version)
- Ollama must be running with `qwen2.5:7b` model pulled

**SSH Access:** Not configured. Direct local access or RDP to the Windows machine.

**Credentials location:** `.env` file in project root (never committed to git)

---

## Environment Variables

**See:** [.env.example](.env.example) in project root

| Variable | Purpose |
|----------|---------|
| `BOT_TOKEN` | Telegram bot token from @BotFather |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Path to Google service account credentials JSON file |
| `GOOGLE_SHEETS_ID` | Google Sheets file ID (`1usCdf5i1EQteTV7KL16sI9Ns_yzVbaKi`) |
| `YOUGILE_API_KEY` | YouGile REST API key |
| `OLLAMA_BASE_URL` | Ollama server URL (default: `http://localhost:11434`) |
| `WHISPER_MODEL` | faster-whisper model name (default: `small`) |
| `WHISPER_LANGUAGE` | faster-whisper transcription language hint (default: `ru`) |
| `WHISPER_BEAM_SIZE` | faster-whisper beam search size for better voice recognition (default: `5`) |
| `WHISPER_VAD_FILTER` | enable faster-whisper VAD filter for voice notes (default: `true`) |
| `DIGEST_TIME` | Morning digest send time in HH:MM format (e.g., `09:00`) |
| `DIGEST_CHAT_ID` | Telegram chat/group ID to send the morning digest to |
| `CALCULATORS_DIR` | Absolute path to the folder containing Excel calculator files |
| `DATA_DIR` | Absolute path to `data/` folder for SQLite DB and temp files |

---

## Deployment Triggers

**Production:** Manual start — `python -m bot.main` or Windows Task Scheduler / Windows Service wrapper.

**No CI/CD configured** — local-only deployment, no remote git server.

---

## Pre-Deploy Checklist

- [ ] Verify `.env` is populated with all required variables
- [ ] Verify Ollama is running: `ollama list` shows `qwen2.5:7b`
- [ ] Verify Excel calculator files are present in `CALCULATORS_DIR`
- [ ] Verify Google service account JSON file exists at path in `GOOGLE_SERVICE_ACCOUNT_JSON`
- [ ] Verify named range `МЕСТО_ЧЕРТЕЖА` exists in each Excel calculator's КП sheet
- [ ] Test bot responds to `/start`

---

## Rollback Procedure

**Rollback:** `git checkout <previous-commit>` and restart the bot process.

**No database migrations to rollback** — SQLite schema is created with `IF NOT EXISTS`, additive changes only.

**Approximate time:** ~1 minute (restart only).

---

## Environments

**Production:** Local Windows server — single environment, no staging.

---

## Monitoring & Observability

### Logging

**Where:** stdout + log file (`data/bot.log` — path configurable)
**Format:** Plain text with timestamps via Python `logging` module

### Error Tracking

**Tool:** None configured initially
**Config:** Errors logged to `data/bot.log`; critical errors sent to admin Telegram chat via bot

### Health Checks

**Endpoint:** None (no HTTP server)
**Checks:** Bot process alive = healthy; Ollama and Sheets API checked on first use each day

### Metrics

**Analytics:** None
**Key indicators (manual):** Morning digest sends successfully, PDFs generated without COM errors
