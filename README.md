# 🍕 Daily Pizzeria Ads Optimization Agent

Autonomous PPC growth agent for a local pizzeria Google Ads campaign. Pulls live search-term performance and Keyword Planner data, runs it through Gemini, generates a daily optimization brief, tracks its own 7-day forecasts for accuracy, and broadcasts the result to Telegram. Runs unattended every morning via GitHub Actions.

## How It Works

```
Google Ads ──► agent.py ──► Gemini ──► growth_brief.md ──► Telegram
                  │
                  └──► agent_data.db (7-day forecast tracking)
```

1. **Extract** — Pull yesterday's search-term performance + Keyword Planner ideas from Google Ads API.
2. **Audit** — Compare forecasts made 7 days ago against actual results (stored in SQLite).
3. **Analyze** — Send metrics to Gemini, which returns a Markdown brief: performance check, negative-match exclusions, keyword additions, 7-day forecast.
4. **Persist** — Store the new forecast for future validation.
5. **Notify** — Format brief into HTML and broadcast to Telegram.

## Pipeline Detail

| Phase | Function | Purpose |
|-------|----------|---------|
| 1 | `init_db`, `check_past_predictions`, `store_new_prediction` | SQLite forecast tracking + 7-day accuracy audit |
| 2 | `get_yesterdays_performance`, `get_keyword_planner_ideas` | Google Ads data extraction |
| 3 | `generate_with_retry`, `run_optimization_agent` | Gemini orchestration w/ backoff + model fallback |
| 4 | `send_telegram_brief` | HTML-formatted Telegram broadcast |

- **Gemini resilience** — retries with exponential backoff on 503/429/overload, falls back `gemini-2.5-flash` → `gemini-2.0-flash`.
- **Forecast loop** — agent writes a `DATA_PAYLOAD: [clicks, conversions]` block each run; 7 days later it audits prediction vs. actual.

## Requirements

- Python 3.12
- Google Ads API access (developer token + OAuth) → `google-ads.yaml`
- Gemini API key
- Telegram bot token + chat ID

## Setup

```bash
git clone https://github.com/touhid-imam/pizza-agent.git
cd pizza-agent
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
```

### Credentials

Create `google-ads.yaml` (Google Ads OAuth config) in repo root, and a `.env` file:

```env
GEMINI_API_KEY=your_key
TELEGRAM_BOT_TOKEN=your_token
TELEGRAM_CHAT_ID=your_chat_id
```

> All credential files (`.env`, `google-ads.yaml`, `client_secret.json`) are gitignored. Never commit them.

### Configuration

Edit constants at top of `agent.py`:

| Constant | Default | Meaning |
|----------|---------|---------|
| `CUSTOMER_ID` | `8031045270` | Google Ads account ID |
| `SEED_KEYWORD` | `pizza delivery` | Keyword Planner seed |
| `DATABASE_NAME` | `agent_data.db` | Local SQLite store |
| `REPORT_OUTPUT` | `growth_brief.md` | Generated brief path |

## Run Locally

```bash
python3 agent.py
```

Outputs `growth_brief.md` and sends the Telegram brief.

## Automated Schedule

`.github/workflows/run_agent.yml` runs daily at **5:00 AM Arizona/Phoenix Time** (`0 12 * * *` UTC — MST is UTC-7 year-round, no DST). Manual trigger available via the **Run workflow** button (`workflow_dispatch`).

### Required GitHub Secrets

Set under **Settings → Secrets and variables → Actions**:

| Secret | Notes |
|--------|-------|
| `GOOGLE_ADS_YAML_BASE64` | `base64 -i google-ads.yaml` output |
| `GEMINI_API_KEY` | |
| `TELEGRAM_BOT_TOKEN` | |
| `TELEGRAM_CHAT_ID` | |

Workflow decodes `GOOGLE_ADS_YAML_BASE64` back into `google-ads.yaml` at runtime. On failure, a Telegram alert with the run link is sent.

## Project Structure

```
agent.py                      # Main pipeline
requirements.txt              # Pinned dependencies
.github/workflows/run_agent.yml  # Daily scheduled run
agent_data.db                 # Forecast history (gitignored)
growth_brief.md               # Latest brief (gitignored)
google-ads.yaml / .env        # Credentials (gitignored)
```

## Dependencies

`google-ads` · `google-genai` · `pandas` · `requests` · `python-dotenv` (pinned in `requirements.txt`)
