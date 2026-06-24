# 📱 CellPoint Daily Ads Report Agent

Autonomous Google Ads reporting agent for **CellPoint Mobile**, a cell phone sales & electronics repair shop. Every morning it pulls the campaign's live performance, search terms, and call-log details from the Google Ads API, sends the data to Gemini for an executive PPC brief, and broadcasts the result to Telegram. Runs unattended via GitHub Actions — no server required.

## How It Works

```
Google Ads API ──► agent.py ──► Gemini ──► Telegram
   (performance,                  (brief)
    search terms,
    call logs)
```

1. **Extract** — Query the target campaign for performance metrics, yesterday's search terms, and the latest 15 call-log entries.
2. **Analyze** — Send the data summary to Gemini (`gemini-2.5-flash`) acting as a PPC growth engineer. It flags wasted spend on irrelevant queries and suggests local repair keywords.
3. **Format** — Convert Markdown bold to balanced Telegram HTML.
4. **Notify** — Post the brief + dashboard call-log table to Telegram.

## Requirements

- Python 3.12
- Google Ads API access (developer token + OAuth) → `google-ads.yaml`
- Gemini API key
- Telegram bot token + chat ID

## Configuration (Environment Variables)

Nothing sensitive is hardcoded. The script reads everything from the environment (loaded from `.env` locally, or GitHub Secrets in CI):

| Variable | Meaning |
|----------|---------|
| `CUSTOMER_ID` | Google Ads account ID (digits only, no dashes) |
| `CELLPOINT_CAMPAIGN_ID` | Campaign ID every query is isolated to |
| `GEMINI_API_KEY` | Gemini API key |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token |
| `TELEGRAM_CHAT_ID` | Telegram chat/channel ID |

Plus `google-ads.yaml` (Google Ads OAuth config) in the repo root.

> `.env`, `google-ads.yaml`, and `client_secret.json` are gitignored. Never commit them.

## Run Locally

```bash
git clone https://github.com/touhid-imam/phone-ads-report-agent.git
cd phone-ads-report-agent
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt

# create .env with the 5 variables above + place google-ads.yaml in repo root
python3 agent.py
```

## Automated Schedule

`.github/workflows/run_agent.yml` runs daily at **6:00 AM Arizona/Phoenix Time** (`0 13 * * *` UTC — Arizona is UTC-7 year-round, no DST). Manual run available via the **Run workflow** button (`workflow_dispatch`).

> Note: GitHub Actions cron is best-effort. During peak hours the run can be delayed 5–30 min, so the message arrives *around* 6 AM, not exactly on the minute.

### Required GitHub Secrets

Set under **Settings → Secrets and variables → Actions → New repository secret**:

| Secret | Value |
|--------|-------|
| `GOOGLE_ADS_YAML_BASE64` | `base64 -i google-ads.yaml` output |
| `GEMINI_API_KEY` | your Gemini key |
| `TELEGRAM_BOT_TOKEN` | your bot token |
| `TELEGRAM_CHAT_ID` | your chat ID |
| `CELLPOINT_CAMPAIGN_ID` | target campaign ID |
| `CUSTOMER_ID` | Google Ads account ID |

The workflow decodes `GOOGLE_ADS_YAML_BASE64` back into `google-ads.yaml` at runtime. On any failure a Telegram alert with the run link is sent.

## Project Structure

```
agent.py                         # Main pipeline
requirements.txt                 # Pinned dependencies
.github/workflows/run_agent.yml  # Daily scheduled run
google-ads.yaml / .env           # Credentials (gitignored)
```

## Dependencies

`google-ads` · `google-genai` · `pandas` · `requests` · `python-dotenv` (pinned in `requirements.txt`)
