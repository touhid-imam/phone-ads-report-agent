import os
import re
import requests
from google.ads.googleads.client import GoogleAdsClient
from google import genai
from google.genai import types
from dotenv import load_dotenv  # <-- FIXED THIS LINE

# Load environment variables if running locally
load_dotenv() if os.path.exists(".env") else None  # <-- FIXED THIS LINE

# Initialize API Clients
client_ads = GoogleAdsClient.load_from_storage("google-ads.yaml")
client_gemini = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
ga_service = client_ads.get_service("GoogleAdsService")

# Pull IDs securely from the environment
CELLPOINT_CAMPAIGN_ID = os.getenv("CELLPOINT_CAMPAIGN_ID")

# Single campaign every query is isolated to. Defaults to the env campaign id so
# the script keeps running; replace with a literal id to target another campaign.
TARGET_CAMPAIGN_ID = os.getenv("CELLPOINT_CAMPAIGN_ID", "YOUR_CAMPAIGN_ID_HERE")

# Explicitly enforce CellPoint Mobile's own account on every API request so the
# script never pulls data from other clients under the manager account. Pulled
# from the environment so the account id is never hardcoded in source control.
CUSTOMER_ID = os.getenv("CUSTOMER_ID")
if not CUSTOMER_ID:
    raise SystemExit("CUSTOMER_ID environment variable is not set.")

# 2. Define Query Conditions
query_performance = f"""
    SELECT campaign.name, metrics.clicks, metrics.cost_micros, metrics.conversions, metrics.phone_calls 
    FROM campaign WHERE campaign.id = {TARGET_CAMPAIGN_ID}
"""

query_search_terms = f"""
    SELECT search_term_view.search_term, metrics.clicks, metrics.cost_micros 
    FROM search_term_view WHERE campaign.id = {TARGET_CAMPAIGN_ID} AND segments.date DURING YESTERDAY
"""

# call_view rejects segments.date (PROHIBITED_SEGMENT_IN_SELECT_OR_WHERE_CLAUSE),
# so isolate by campaign.id only (verified valid on call_view), no date filter.
query_call_details = f"""
    SELECT call_view.call_duration_seconds, call_view.caller_area_code, call_view.start_call_date_time, call_view.call_status
    FROM call_view WHERE campaign.id = {TARGET_CAMPAIGN_ID}
    ORDER BY call_view.start_call_date_time DESC
    LIMIT 15
"""

# 3. Pull Performance and Search Terms Metrics
print("📥 Fetching metrics from Google Ads API...")
response_perf = ga_service.search(
    customer_id=CUSTOMER_ID, query=query_performance)
clicks, conversions, phone_calls, total_cost = 0, 0, 0, 0.0

for row in response_perf:
    clicks = row.metrics.clicks
    conversions = row.metrics.conversions
    phone_calls = row.metrics.phone_calls
    total_cost = row.metrics.cost_micros / 1000000.0

response_terms = ga_service.search(
    customer_id=CUSTOMER_ID, query=query_search_terms)
terms_list = []
for row in response_terms:
    terms_list.append(
        f"Term: {row.search_term_view.search_term} | Clicks: {row.metrics.clicks}")
terms_summary = "\n".join(
    terms_list) if terms_list else "No search terms recorded."

data_summary = f"Campaign Performance:\nClicks: {clicks}\nConversions: {conversions}\nTotal Calls: {phone_calls}\nCost: ${total_cost:.2f}\n\nSearch Terms:\n{terms_summary}"

# 4. Parse Log Details to Mirror Your Dashboard UI Table
print("📊 Processing daily call log histories...")
call_logs_summary = ""
try:
    response_calls = ga_service.search(
        customer_id=CUSTOMER_ID, query=query_call_details)
    call_count = 0
    for row in response_calls:
        call_count += 1
        status = row.call_view.call_status.name
        duration = row.call_view.call_duration_seconds
        area_code = row.call_view.caller_area_code or "Unknown"
        start_time = row.call_view.start_call_date_time or "N/A"
        time_clean = start_time.split(
            ".")[0] if " " in start_time else start_time
        call_logs_summary += f"• 📞 Call {call_count}: From ({area_code}) | Duration: {duration}s | Status: {status} | Time: {time_clean}\n"
    if not call_logs_summary:
        call_logs_summary = "0 phone calls tracked yesterday."
except Exception as e:
    print(f"⚠️ call_view query failed: {e}")
    call_logs_summary = f"Detailed dashboard call logs unavailable (reason: {e})."

# 5. Hand Off to Gemini for Intelligence Assessment
print("🧠 Generating executive brief via Gemini SDK...")
response = client_gemini.models.generate_content(
    model='gemini-2.5-flash',
    contents=data_summary,
    config=types.GenerateContentConfig(
        system_instruction="""
        You are an elite PPC Growth Engineer optimizing Google Search Ads for 'CellPoint', a cell phone sales and electronic repair shop.
        Analyze the data. Provide a professional, concise executive summary brief for Telegram.
        Identify wasted spend on irrelevant user queries (e.g. mobile games, wallpapers) and suggest local keyword matches (screen repair, battery replacement).
        Ensure all HTML markup tags like <b> and </b> are perfectly balanced.
        """
    )
)

# Convert markdown bold to balanced HTML bold. Pairing each **...** guarantees
# matched <b></b> tags so Telegram's HTML parser doesn't choke on stray end tags.
clean_text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", response.text, flags=re.S)

# 6. Post Package Payload straight to Telegram API channel
payload = {
    "chat_id": os.getenv("TELEGRAM_CHAT_ID"),
    "text": f"📱 <b>CELLPOINT MOBILE</b> 📱\nDaily Ads Brief\n\n{clean_text}\n\n📊 <b>DASHBOARD CALL DETAILS LOG</b>\n{call_logs_summary}",
    "parse_mode": "HTML"
}

res = requests.post(
    f"https://api.telegram.org/bot{os.getenv('TELEGRAM_BOT_TOKEN')}/sendMessage", json=payload)
res.raise_for_status()
print("🚀 Broadcast sent successfully!")
