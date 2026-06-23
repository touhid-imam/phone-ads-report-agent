import os
import re
import sqlite3
import time
from datetime import datetime, timedelta
import pandas as pd
import requests
from dotenv import load_dotenv
from google.ads.googleads.client import GoogleAdsClient
from google import genai

load_dotenv()  # Load GEMINI_API_KEY, TELEGRAM_BOT_TOKEN, and TELEGRAM_CHAT_ID from .env

# ==========================================
# CONFIGURATION
# ==========================================
CUSTOMER_ID = "8031045270"
SEED_KEYWORD = "pizza delivery"  # Core business offer for keyword planning
DATABASE_NAME = "agent_data.db"
REPORT_OUTPUT = "growth_brief.md"

# Initialize Client Configurations
ads_client = GoogleAdsClient.load_from_storage(path="google-ads.yaml")
ai_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])

# ==========================================
# PHASE 1: DATABASE & PREDICTION LOGIC
# ==========================================


def init_db():
    """Initializes local storage to track 7-day performance forecasting accuracy."""
    conn = sqlite3.connect(DATABASE_NAME)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS predictions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date_created TEXT,
            target_date TEXT,
            predicted_clicks INTEGER,
            predicted_conversions REAL,
            actual_clicks INTEGER DEFAULT NULL,
            actual_conversions REAL DEFAULT NULL,
            checked INTEGER DEFAULT 0
        )
    ''')
    conn.commit()
    conn.close()


def check_past_predictions(actual_clicks, actual_conversions):
    """Evaluates forecasts made exactly 7 days ago against live execution data."""
    conn = sqlite3.connect(DATABASE_NAME)
    cursor = conn.cursor()
    seven_days_ago = (datetime.now() - timedelta(days=7)).strftime('%Y-%m-%d')

    cursor.execute('''
        SELECT id, predicted_clicks, predicted_conversions 
        FROM predictions WHERE date_created = ? AND checked = 0
    ''', (seven_days_ago,))
    row = cursor.fetchone()

    evaluation_text = "### 🔮 7-Day Forecast Evaluation\nNo predictions are due for verification today."

    if row:
        pred_id, pred_clicks, pred_conv = row
        cursor.execute('''
            UPDATE predictions 
            SET actual_clicks = ?, actual_conversions = ?, checked = 1 
            WHERE id = ?
        ''', (actual_clicks, actual_conversions, pred_id))
        conn.commit()

        c_var = ((actual_clicks - pred_clicks) /
                 pred_clicks * 100) if pred_clicks > 0 else 0
        conv_var = ((actual_conversions - pred_conv) /
                    pred_conv * 100) if pred_conv > 0 else 0

        evaluation_text = f"""### 🔮 7-Day Forecast Evaluation
*Forecasts generated 7 days ago have been audited against actual account performance metrics:*

* **Clicks**: Projected: **{pred_clicks}** | Actual: **{actual_clicks}** ({c_var:+.1f}% Variance)
* **Conversions**: Projected: **{pred_conv}** | Actual: **{actual_conversions}** ({conv_var:+.1f}% Variance)
"""
    conn.close()
    return evaluation_text


def store_new_prediction(predicted_clicks, predicted_conversions):
    """Saves the current AI forecast to database for future 7-day validation checks."""
    conn = sqlite3.connect(DATABASE_NAME)
    cursor = conn.cursor()
    today = datetime.now().strftime('%Y-%m-%d')
    target = (datetime.now() + timedelta(days=7)).strftime('%Y-%m-%d')
    cursor.execute('''
        INSERT INTO predictions (date_created, target_date, predicted_clicks, predicted_conversions)
        VALUES (?, ?, ?, ?)
    ''', (today, target, int(predicted_clicks), float(predicted_conversions)))
    conn.commit()
    conn.close()

# ==========================================
# PHASE 2: GOOGLE ADS DATA EXTRACTION
# ==========================================


def get_yesterdays_performance():
    """Extracts raw query performance parameters from live campaigns."""
    ga_service = ads_client.get_service("GoogleAdsService")
    query = """
        SELECT metrics.impressions, metrics.clicks, metrics.cost_micros, 
               metrics.conversions, search_term_view.search_term
        FROM search_term_view WHERE segments.date DURING YESTERDAY
    """
    try:
        response = ga_service.search(customer_id=CUSTOMER_ID, query=query)
        data = [{"Term": r.search_term_view.search_term, "Clicks": r.metrics.clicks,
                 "Cost": r.metrics.cost_micros/1000000, "Conversions": r.metrics.conversions} for r in response]
        return pd.DataFrame(data)
    except Exception as e:
        print(f"⚠️ Performance Extraction Warning: {e}")
        return pd.DataFrame()


def get_keyword_planner_ideas():
    """Extracts live search volume trend arrays from Google's Keyword Planner engine."""
    keyword_service = ads_client.get_service("KeywordPlanIdeaService")
    request = ads_client.get_type("GenerateKeywordIdeasRequest")
    request.customer_id = CUSTOMER_ID
    request.keyword_seed.keywords.extend([SEED_KEYWORD])
    request.language = "languageConstants/1000"       # English
    request.geo_target_constants.append(
        "geoTargetConstants/2840")  # US Nationwide

    try:
        response = keyword_service.generate_keyword_ideas(request=request)
        data = [{"Suggested Keyword": r.text,
                 "Monthly Volume": r.keyword_idea_metrics.avg_monthly_searches} for r in response]
        return pd.DataFrame(data).head(15)
    except Exception as e:
        # Explorer-access tokens cannot call the Keyword Planner. Warn and continue.
        print(f"⚠️ Keyword Planner Extraction Warning: {e}")
        return None

# ==========================================
# PHASE 4: TELEGRAM NOTIFICATION PIPELINE
# ==========================================


def _balance_bold_tags(text):
    """Rebuilds <b>/</b> so every open tag has a matching close.

    Walks the tags left to right: closes a dangling <b> before opening a new one,
    drops orphan </b> with no open partner, and appends a final </b> if one is
    left open. Guarantees Telegram's HTML parser accepts the bold entities.
    """
    out = []
    open_count = 0
    for token in re.split(r"(</?b>)", text):
        if token == "<b>":
            if open_count > 0:          # already open -> close before reopening
                out.append("</b>")
                open_count -= 1
            out.append("<b>")
            open_count += 1
        elif token == "</b>":
            if open_count == 0:         # orphan close -> drop it
                continue
            out.append("</b>")
            open_count -= 1
        else:
            out.append(token)
    if open_count > 0:                  # dangling open -> close at the end
        out.append("</b>" * open_count)
    return "".join(out)


def send_telegram_brief(file_path):
    """Parses and formats the finalized performance brief into a beautifully polished Telegram alert."""
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")

    if not bot_token or not chat_id:
        print(
            "⚠️ Telegram credentials missing in environment variables. Skipping broadcast.")
        return

    try:
        with open(file_path, "r") as f:
            report_text = f.read()

        # 1. Clean up core markdown syntax that makes Telegram layout messy
        report_text = report_text.replace("&", "&amp;").replace(
            "<", "&lt;").replace(">", "&gt;")

        # Remove markdown headers and replace them with elegant typography breaks
        report_text = report_text.replace(
            "# 🍕 Daily Pizzeria Ads Optimization Brief", "")
        report_text = report_text.replace(
            "## PPC Growth Optimization Report: Local Pizzeria Campaign", "")

        report_text = report_text.replace(
            "### 1. Performance Check", "<b>───────────────────\n📊 1. PERFORMANCE CHECK</b>")
        report_text = report_text.replace(
            "### 2. Negative Match Exclusions", "<b>───────────────────\n🚫 2. NEGATIVE MATCH EXCLUSIONS</b>")
        report_text = report_text.replace(
            "### 3. High-Performance Keyword Additions", "<b>───────────────────\n🚀 3. KEYWORD ADDITIONS</b>")
        report_text = report_text.replace(
            "### 4. 7-Day Forecasting Forecast", "<b>───────────────────\n📈 4. 7-DAY FORECASTING</b>")
        report_text = report_text.replace(
            "### 🔮 7-Day Forecast Evaluation", "<b>🔮 HISTORICAL AUDIT EVALUATION</b>")

        # Convert paired Markdown bold (**text**) to balanced HTML <b>...</b>.
        # Old code did two sequential .replace("**", ...) calls which turned every
        # ** into <b> (the second replace found nothing), producing unclosed tags.
        report_text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>",
                             report_text, flags=re.DOTALL)
        # Drop any leftover stray ** that had no matching partner.
        report_text = report_text.replace("**", "")

        # Replace messy markdown bullets with clean, aligned emojis
        report_text = report_text.replace("* ", "• ").replace("* ", "• ")

        # Final safety net: ensure every <b> has a matching </b>, else Telegram's
        # strict HTML parser rejects the whole payload (error_code 400).
        report_text = _balance_bold_tags(report_text)

        # 2. Wrap everything in a premium layout header and footer
        formatted_brief = (
            "🍕 <b>JIMMY & JOE'S PIZZERIA</b> 🍕\n"
            "🗓️ <i>Daily Ads Optimization Brief</i>\n"
            f"{report_text.strip()}\n\n"
            "🏁 <i>End of daily diagnostic sweep.</i>"
        )

        # Enforce Telegram character limitations safely
        if len(formatted_brief) > 4000:
            formatted_brief = formatted_brief[:4000] + \
                "\n\n<b>...[Truncated, view workspace file]</b>"
            # Truncation may have sliced through a tag; rebalance the whole payload.
            formatted_brief = _balance_bold_tags(formatted_brief)

        url = f"https://api.telegram.org/bot{bot_token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": formatted_brief,
            "parse_mode": "HTML"
        }

        response = requests.post(url, json=payload)
        if response.status_code == 200:
            print("📱 Performance brief successfully transmitted to Telegram!")
        else:
            print(f"❌ Telegram API Error Payload: {response.text}")
            # HTML rejected anyway -> strip tags and resend as plain text so the
            # brief still gets delivered instead of being lost entirely.
            plain = re.sub(r"</?[a-z]+>", "", formatted_brief)
            fallback = requests.post(
                url, json={"chat_id": chat_id, "text": plain})
            if fallback.status_code == 200:
                print("📱 Delivered as plain-text fallback.")
            else:
                print(f"❌ Plain-text fallback also failed: {fallback.text}")
    except Exception as e:
        print(f"❌ Failed to dispatch Telegram broadcast: {e}")
# ==========================================
# PHASE 3: AGENT COORDINATION PIPELINE
# ==========================================


def generate_with_retry(prompt, models=("gemini-2.5-flash", "gemini-2.0-flash"), retries=4):
    """Calls Gemini with exponential backoff + model fallback to ride out 503 overloads."""
    for model in models:
        for attempt in range(retries):
            try:
                response = ai_client.models.generate_content(
                    model=model, contents=prompt)
                return response.text
            except Exception as e:
                msg = str(e)
                # Only retry on transient overload/unavailable; fail fast otherwise
                if "503" in msg or "UNAVAILABLE" in msg or "429" in msg or "overloaded" in msg.lower():
                    wait = 2 ** attempt
                    print(
                        f"⏳ {model} busy (attempt {attempt+1}/{retries}). Retry in {wait}s...")
                    time.sleep(wait)
                    continue
                print(f"❌ Gemini error on {model}: {e}")
                return None
        print(f"↪️ {model} still unavailable. Falling back to next model...")
    return None


def run_optimization_agent():
    init_db()

    print("📥 Pulling real-time execution matrices from active campaigns...")
    perf_df = get_yesterdays_performance()

    print("📥 Extracting contextual discovery arrays from Keyword Planner API...")
    planner_df = get_keyword_planner_ideas()

    # Calculate historical aggregates for prediction context
    total_clicks = int(perf_df['Clicks'].sum()) if not perf_df.empty else 0
    total_conv = float(perf_df['Conversions'].sum()
                       ) if not perf_df.empty else 0

    print("🧐 Evaluating past forecast validation tables...")
    historical_audit = check_past_predictions(total_clicks, total_conv)

    print("🧠 Orchestrating generative optimization pipeline with Gemini...")
    prompt = f"""
    You are an AI PPC Growth Engineer managing search operations for a local pizzeria campaign.
    Analyze our active production traffic metrics alongside Google Keyword Planner suggestions.
    
    Active Traffic Matrix (Yesterday):
    {perf_df.to_string(index=False) if not perf_df.empty else "No search traffic recorded yesterday."}
    
    Google Keyword Planner Suggestions:
    {planner_df.to_string(index=False) if planner_df is not None and not planner_df.empty else "No external planner vectors found."}
    
    Generate a precise Markdown optimization report covering:
    1. **Performance Check**: Brief execution audit of yesterday's search volume, conversion cost, and efficiency anomalies.
    2. **Negative Match Exclusions**: Isolate explicit terms showing non-converting intent (wasted spend) that should be excluded.
    3. **High-Performance Keyword Additions**: Select 3 specific keywords from the planner suggestions to target for maximum volume. Provide clear match type recommendations (e.g., "Phrase Match" or [Exact Match]).
    4. **7-Day Forecasting Forecast**: Provide two plain numbers representing a 7-day projection: predicted total clicks and predicted total conversions for the upcoming week based on current trends.
    
    CRITICAL: At the very end of your response, output a single data payload block matching this exact formatting convention for automated database extraction:
    DATA_PAYLOAD: [CLICKS_NUMBER, CONVERSIONS_NUMBER]
    """

    # Core API call with retry + model fallback to survive transient 503 overloads
    raw_output = generate_with_retry(prompt)
    if raw_output is None:
        print("❌ Gemini unavailable after retries. Aborting brief generation.")
        return
    clean_output = raw_output

    # Parse the data payload to store the prediction cleanly
    try:
        if "DATA_PAYLOAD:" in raw_output:
            # Safely separate report text from operational tracking data
            clean_output = raw_output.split("DATA_PAYLOAD:")[0].strip()

            payload_str = raw_output.split(
                "DATA_PAYLOAD:")[-1].strip().strip("[]")
            pred_clicks, pred_conv = [float(x.strip())
                                      for x in payload_str.split(",")]
            store_new_prediction(pred_clicks, pred_conv)
    except Exception as e:
        print(f"⚠️ Metadata Extraction Warning: {e}")

    # Combine the historical validation card with the clean optimization report
    final_report = f"# 🍕 Daily Pizzeria Ads Optimization Brief\n\n{historical_audit}\n\n{clean_output}"

    with open(REPORT_OUTPUT, "w") as f:
        f.write(final_report)

    print(
        f"✅ Optimization brief output successfully generated inside '{REPORT_OUTPUT}'!")

    # Fire the notification alert engine
    send_telegram_brief(REPORT_OUTPUT)


if __name__ == "__main__":
    run_optimization_agent()
