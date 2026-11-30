"""
Campaign Analytics Agent - Starter Template

This is your main file. Build an agent that can answer questions about
campaign performance using the SQLite database.

Usage:
    python agent.py
"""



##########################################################################################
# 
# GENERAL INFO FOR THE EXERCISE
#
##########################################################################################
#
# 1) HOW TO RUN :
#
# (Open PowerShell in the project folder, where agent.py and data/ are located.)
#
#### First-time setup only:
####   uv python install 3.12
####   uv sync --locked --python 3.12
####   if (-not (Test-Path .env)) { Copy-Item .env.example .env }
#### Set GOOGLE_API_KEY in .env with a key from https://aistudio.google.com/apikey.
#
#
# To start the agent:
#   .\.venv\Scripts\python.exe .\agent.py
#
#
# (Type your question at "You >". Type quit to exit.)
# ([SQL] shows the query sent to SQLite.)
# ([Tool] compare_campaigns confirms the dedicated comparison tool was called.)
#
##########################################################################################
#
# 2) THE QUESTIONS I ASKED THROUGHOUT THIS EXERCISE
#
# (Type only the question at "You >". The expected answers are for checking.)
#
# (1) What campaigns do we have?
#     Expected: Five campaigns.
#
# (2) Which campaign has the most clicks?
#     Expected: New Year Promo, 27 clicks.
#
# (3) What's the conversion rate for that campaign?
#     (Ask this right after question (2), in the same session.)
#     Expected: 29.63%, from 8 conversions and 27 clicks.
#
# (4) Show me clicks, conversions, and conversion rate by location across
#     all campaigns combined. Sort by clicks, highest first.
#     Expected: Six locations, 117 clicks and 26 conversions in total.
#
# (5) What's the conversion rate for Winter Launch?
#     Expected: Campaign not found.
#
# (6) Compare all five campaigns by clicks, conversions, and conversion rate.
#     Explain which campaign leads on each metric.
#
# (7) Show the database schema and explain what additional analyses are possible.
#
# (8) I want the total clicks per date.
#     Expected: 86 dates with at least one click, 117 clicks in total.
#
# (9) What's the conversion rate for Summer Sale?
#     Expected: 16.00%, from 4 conversions and 25 clicks.
#
##########################################################################################
#
# 3) BONUS
#
# First bonus: Add a tool to compare two campaigns.
#
# (1) Compare the first two campaigns.
#     Look for [Tool] compare_campaigns in the terminal.
#     Summer Sale: $1,876.74 spend, 25 clicks, 4 conversions, 16.00%.
#     Back to School: $1,458.84 spend, 23 clicks, 5 conversions, 21.74%.
#
# (2) Compare Summer Sale and Winter Launch.
#     Expected: The comparison tool identifies Winter Launch as missing.
#
##########################################################################################
#
# 4) HOW TO USE SQLITE IN VS CODE
#    (Install the SQLite extension)
# To view a table:
# (1) Press Ctrl+Shift+P, choose "SQLite: Open Database",
#     and select data/campaigns.db.
# (2) In SQLite Explorer, expand campaigns.db.
# (3) Hover over campaigns, ads, or events and click ▶ (Show Table).
#     (This opens a paginated preview.)
#
# To run your own SQL:
# (1) Press Ctrl+Shift+P and choose "SQLite: New Query".
# (2) Paste one SQL query into the editor. Leave out the leading "#" signs.
# (3) If needed, choose "SQLite: Use Database" and select campaigns.db.
# (4) Press Ctrl+Shift+P and choose "SQLite: Run Query".
#     The result appears in the results panel.
#
# Example 1: List the campaigns.
# SELECT id, name, budget, status FROM campaigns ORDER BY id;
#
# Example 2: Count events by type across the entire database.
# Expected: 117 clicks, 26 conversions, and 357 views.
# SELECT event_type, COUNT(*) AS total
# FROM events
# GROUP BY event_type
# ORDER BY event_type;
#
# Example 3: View the 27 individual clicks for New Year Promo.
# SELECT id AS event_id, ad_id, event_type, timestamp
# FROM events
# WHERE ad_id IN (11, 12, 13) AND event_type = 'click'
# ORDER BY id;
#
##########################################################################################





import re
import sqlite3
import os
from dotenv import load_dotenv
from pathlib import Path

# Load environment variables from .env file
load_dotenv()

# Database path
DB_PATH = "data/campaigns.db"


# =============================================================================
# STEP 1: Database Helper Functions (DONE - use these!)
# =============================================================================


# Old 'get_db_connection()'
''' 
def get_db_connection():
    """Create a connection to the SQLite database."""
    return sqlite3.connect(DB_PATH)
'''

# New 'get_db_connection()'
def get_db_connection():
    """Open the supplied SQLite database in read-only mode."""
    db_path = Path(__file__).resolve().parent / DB_PATH
    conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
    conn.execute("PRAGMA query_only = ON")
    return conn



def run_query(query: str, params: tuple = ()) -> list[dict]:
    """
    Execute a SQL query and return results as a list of dictionaries.

    Args:
        query: SQL query string

    Returns:
        List of dictionaries, where each dict is a row
    """
    conn = get_db_connection()
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    try:
        cursor.execute(query, params)
        rows = cursor.fetchall()
        return [dict(row) for row in rows]
    except Exception as e:
        return [{"error": str(e)}]
    finally:
        conn.close()


# =============================================================================
# STEP 2: Define Tools for the Agent
# =============================================================================

def query_database(sql_query: str) -> str:
    """
    Execute a SQL query against the campaign database.

    Use this tool to get data about campaigns, ads, and events.

    Tables available:
    - campaigns: id, name, budget, start_date, end_date, status
    - ads: id, campaign_id, title, format, spend
    - events: id, ad_id, event_type (view/click/conversion), user_age, user_location, timestamp

    Args:
        sql_query: A valid SQL query

    Returns:
        Query results as a formatted string
    """
    
    # This shows the Query that the LLM runs :
    print(f"\n[SQL] {sql_query}", flush=True)    
    
    results = run_query(sql_query)
    return str(results)


def get_schema() -> str:
    """
    Get the database schema to understand the available tables and columns.

    Returns:
        Database schema information
    """
    schema_query = """
    SELECT name, sql FROM sqlite_master
    WHERE type='table' AND name NOT LIKE 'sqlite_%'
    """
    results = run_query(schema_query)
    return str(results)


# =============================================================================
# STEP 3: Create and Configure the Agent
# =============================================================================

# TODO: Import the Agent class from Google ADK
from google.adk.agents import Agent
from google.adk.agents.callback_context import CallbackContext
from google.genai import types


def list_campaigns() -> list[dict]:
    """List campaign names, budgets, and statuses from the local database."""
    return run_query("SELECT name, budget, status FROM campaigns ORDER BY id")


def _campaign_metric_rows(names: tuple[str, ...] = ()) -> list[dict]:
    """Aggregate spend and event counts separately before joining by campaign."""
    campaign_filter = ""
    if names:
        placeholders = ", ".join("?" for _ in names)
        campaign_filter = f"WHERE c.name COLLATE NOCASE IN ({placeholders})"

    sql = f"""
    WITH spend_by_campaign AS (
        SELECT campaign_id, SUM(spend) AS spend
        FROM ads
        GROUP BY campaign_id
    ),
    events_by_campaign AS (
        SELECT
            a.campaign_id,
            COUNT(CASE WHEN e.event_type = 'view' THEN 1 END) AS views,
            COUNT(CASE WHEN e.event_type = 'click' THEN 1 END) AS clicks,
            COUNT(CASE WHEN e.event_type = 'conversion' THEN 1 END) AS conversions
        FROM ads a
        JOIN events e ON e.ad_id = a.id
        GROUP BY a.campaign_id
    )
    SELECT
        c.name,
        c.budget,
        ROUND(COALESCE(s.spend, 0), 2) AS spend,
        COALESCE(e.views, 0) AS views,
        COALESCE(e.clicks, 0) AS clicks,
        COALESCE(e.conversions, 0) AS conversions,
        ROUND(100.0 * e.conversions / NULLIF(e.clicks, 0), 2)
            AS conversion_rate_pct,
        ROUND(s.spend / NULLIF(e.conversions, 0), 2)
            AS cost_per_conversion
    FROM campaigns c
    LEFT JOIN spend_by_campaign s ON s.campaign_id = c.id
    LEFT JOIN events_by_campaign e ON e.campaign_id = c.id
    {campaign_filter}
    ORDER BY c.id
    """
    return run_query(sql, names)


def get_campaign_metrics() -> dict:
    """Get all campaigns' budgets, total recorded ad spend, and event metrics."""
    print("[Tool] get_campaign_metrics", flush=True)
    rows = _campaign_metric_rows()
    if rows and "error" in rows[0]:
        return rows[0]
    return {"campaigns": rows}


# For the first bonus : "Add a tool to compare two campaigns"
def compare_campaigns(campaign_a: str, campaign_b: str) -> dict:
    """Compare two named campaigns across all recorded events."""
    names = (campaign_a.strip(), campaign_b.strip())

    if not all(names) or names[0].casefold() == names[1].casefold():
        return {"error": "Provide two different campaign names."}

    print("[Tool] compare_campaigns", flush=True)
    rows = _campaign_metric_rows(names)

    if rows and "error" in rows[0]:
        return rows[0]

    matched_names = {row["name"].casefold() for row in rows}
    missing = [name for name in names if name.casefold() not in matched_names]
    if missing:
        return {"error": "Campaign not found.", "missing_campaigns": missing}

    return {"campaigns": rows}



def get_ad_format_metrics() -> dict:
    """Return all-time spend and event metrics by campaign and ad format."""
    print("[Tool] get_ad_format_metrics", flush=True)
    rows = run_query("""
        WITH events_by_ad AS (
            SELECT ad_id,
                COUNT(CASE WHEN event_type = 'view' THEN 1 END) AS views,
                COUNT(CASE WHEN event_type = 'click' THEN 1 END) AS clicks,
                COUNT(CASE WHEN event_type = 'conversion' THEN 1 END) AS conversions
            FROM events
            GROUP BY ad_id
        ),
        formats AS (
            SELECT a.campaign_id, a.format, SUM(a.spend) AS spend,
                SUM(COALESCE(e.views, 0)) AS views,
                SUM(COALESCE(e.clicks, 0)) AS clicks,
                SUM(COALESCE(e.conversions, 0)) AS conversions
            FROM ads a LEFT JOIN events_by_ad e ON e.ad_id = a.id
            GROUP BY a.campaign_id, a.format
        )
        SELECT c.name AS campaign, f.format, ROUND(f.spend, 2) AS spend,
            f.views, f.clicks, f.conversions,
            ROUND(100.0 * f.conversions / NULLIF(f.clicks, 0), 2) AS conversion_rate_pct,
            ROUND(f.spend / NULLIF(f.conversions, 0), 2) AS cost_per_conversion
        FROM formats f JOIN campaigns c ON c.id = f.campaign_id
        ORDER BY c.id, f.format
    """)
    if rows and "error" in rows[0]:
        return rows[0]
    return {"formats": rows}


def _age_band_analysis(campaign_name: str, minimum_clicks: int) -> dict:
    """Summarize event ratios and compare adult bands within campaign and format."""
    age_bands = run_query("""
        WITH labeled_events AS (
            SELECT c.id AS campaign_id, c.name AS campaign, a.format,
                CASE
                    WHEN e.user_age IS NULL THEN 'Unknown'
                    WHEN e.user_age < 18 THEN 'Under 18'
                    WHEN e.user_age < 25 THEN '18-24'
                    WHEN e.user_age < 35 THEN '25-34'
                    WHEN e.user_age < 45 THEN '35-44'
                    WHEN e.user_age < 55 THEN '45-54'
                    ELSE '55+'
                END AS age_band,
                e.event_type
            FROM events e
            JOIN ads a ON a.id = e.ad_id
            JOIN campaigns c ON c.id = a.campaign_id
            WHERE (? = '' OR c.name COLLATE NOCASE = ?)
              AND e.event_type IN ('view', 'click', 'conversion')
        )
        SELECT campaign_id, campaign, format, age_band,
            COUNT(CASE WHEN event_type = 'view' THEN 1 END) AS views,
            COUNT(CASE WHEN event_type = 'click' THEN 1 END) AS clicks,
            COUNT(CASE WHEN event_type = 'conversion' THEN 1 END) AS conversions
        FROM labeled_events
        GROUP BY campaign_id, campaign, format, age_band
        ORDER BY campaign_id, format, age_band
    """, (campaign_name, campaign_name))
    if age_bands and "error" in age_bands[0]:
        return age_bands[0]

    metrics = (
        ("clicks_per_view_pct", "clicks", "views", 30),
        ("conversions_per_click_pct", "conversions", "clicks", minimum_clicks),
    )
    groups = {}
    for row in age_bands:
        for metric, numerator, denominator, _ in metrics:
            row[metric] = 100 * row[numerator] / row[denominator] if row[denominator] else None
        if row["age_band"] not in {"Under 18", "Unknown"}:
            groups.setdefault((row["campaign_id"], row["format"]), []).append(row)

    findings = []
    for peers in groups.values():
        for metric, numerator, denominator, minimum in metrics:
            comparable = [
                row for row in peers
                if row[denominator] >= minimum and row[numerator] <= row[denominator]
            ]
            if len(comparable) < 2:
                continue
            lower = min(comparable, key=lambda row: row[metric])
            higher = max(comparable, key=lambda row: row[metric])
            gap = higher[metric] - lower[metric]
            if gap < 5:
                continue
            if metric == "clicks_per_view_pct":
                hypothesis = "The message or call to action may resonate differently."
                action = "Test a revised message or call to action in the lower-rate band, holding the format and delivery settings comparable."
            else:
                hypothesis = "Tracking, offer fit, or landing-page relevance may contribute to the gap."
                action = "Check conversion tracking first, then test a landing-page variant aligned with the ad."
            findings.append({
                "metric": metric,
                "gap_percentage_points": round(gap, 2),
                "lower_rate_band": lower,
                "higher_rate_band": higher,
                "hypothesis": hypothesis,
                "action": action,
                "success_metric": metric,
            })

    return {
        "breakdown": age_bands,
        "findings": findings,
        "screening": {
            "minimum_views_for_clicks_per_view": 30,
            "minimum_clicks_for_conversions_per_click": minimum_clicks,
            "minimum_gap_percentage_points": 5,
        },
        "next_step": (
            "Validate the observed gaps with a controlled test before changing targeting."
            if findings else
            "Collect more comparable data before changing age targeting."
        ),
        "limitations": (
            "Ratios use recorded event counts. Screening cutoffs are descriptive. "
            "Spend by age band is unavailable, so age-level cost per conversion "
            "and budget reallocations cannot be estimated from this data."
        ),
    }


def get_recommendations(campaign_name: str = "", include_age_bands: bool = False) -> dict:
    """Suggest follow-up actions for one named campaign or all campaigns.

    Set include_age_bands for age-targeting or audience-strategy recommendations.
    """
    print("[Tool] get_recommendations", flush=True)
    requested = campaign_name.strip()
    rows = _campaign_metric_rows((requested,) if requested else ())
    if rows and "error" in rows[0]:
        return rows[0]
    if not rows:
        return {"error": f"Campaign not found: {requested}" if requested else "No campaigns found."}

    # A descriptive screening threshold, not a statistical significance test.
    minimum_clicks = 25 #30
    recommendations = []
    for row in rows:
        spend = row["spend"]
        budget = row["budget"]
        clicks = row["clicks"]
        conversions = row["conversions"]
        actions = []
        if budget is not None and spend > budget:
            actions.append("Reconcile recorded spend against the planned budget.")
        if spend > 0 and conversions == 0:
            actions.append("Verify conversion tracking, then review the landing page or offer.")
        if conversions > clicks:
            actions.append("Check attribution windows and whether a click can generate multiple conversions.")
        if clicks < minimum_clicks:
            actions.append("Collect more click data before making a budget decision.")
        if not actions:
            actions.append("Compare cost per conversion against a comparable campaign or a stated target before testing a budget change.")
        recommendations.append({"evidence": row, "actions": actions})

    result = {
        "recommendations": recommendations,
        "minimum_clicks_for_screening": minimum_clicks,
        "limitations": (
            "Event counts are descriptive. Revenue and click-to-conversion attribution "
            "are unavailable, so these results cannot establish ROAS or incremental lift."
        ),
    }
    if include_age_bands:
        result["age_analysis"] = _age_band_analysis(requested, minimum_clicks)
    return result


# Updated Agent
SPEND_METRIC = re.compile(
    r"\b(?:cpa|cost per (?:conversion|acquisition)|(?:ad |campaign |total )?spend(?:ing)?)\b",
    re.IGNORECASE,
)
EVENT_PERIOD = re.compile(
    r"\b(?:in|during|for|since|from|through|between)\s+"
    r"(?:(?:the|same)\s+)?(?:"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?|"
    r"(?:last|past|previous|this|next)\s+(?:\d+\s+)?(?:days?|weeks?|months?|quarters?|years?)|"
    r"(?:same\s+)?(?:period|date range|month|week|quarter|year)|"
    r"q[1-4]|(?:19|20)\d{2})\b"
    r"|\b(?:daily|weekly|monthly|quarterly|yearly)\b"
    r"|\bby (?:date|day|week|month|quarter|year)\b",
    re.IGNORECASE,
)
PERIOD_FOLLOW_UP = re.compile(
    r"^(?:and\b|what about\b|how about\b|now\b|break (?:that|it) down\b)",
    re.IGNORECASE,
)


def check_period_spend(callback_context: CallbackContext) -> types.Content | None:
    """Answer explicit date-filtered spend requests before the agent plans SQL."""
    message = callback_context.user_content
    prompt = message.parts[0].text if message and message.parts else None
    if not prompt:
        return None

    has_metric = SPEND_METRIC.search(prompt)
    has_period = EVENT_PERIOD.search(prompt)
    if PERIOD_FOLLOW_UP.search(prompt.lstrip()) and bool(has_metric) != bool(has_period):
        # The current user event is already in the session when ADK calls this hook.
        previous = [
            event.content.parts[0].text
            for event in callback_context.session.events
            if event.author == "user" and event.content and event.content.parts
        ]
        if previous and previous[-1] == prompt:
            previous.pop()
        if previous and previous[-1]:
            has_metric = has_metric or SPEND_METRIC.search(previous[-1])
            has_period = has_period or EVENT_PERIOD.search(previous[-1])

    if has_metric and has_period:
        return types.Content(
            role="model",
            parts=[types.Part(text=(
                "Spend and cost per conversion (CPA) cannot be calculated or ranked "
                "for the requested period. The database stores one total spend value "
                "per ad, and only events have timestamps. A date filter can give "
                "conversion counts for that period. All-time CPA is also available."
            ))],
        )
    return None


root_agent = Agent(
    name="campaign_analyst",
    before_agent_callback=check_period_spend,
    # model="gemini-3.5-flash-lite",  # This model was experiencing high demand
    model="gemini-3.1-flash-lite",
    instruction=(
        # Role and campaign discovery. Use the dedicated tool for inventory questions.
        "You are a campaign analytics assistant. "
        "Use list_campaigns when asked which campaigns are available. "
        "First check whether the requested spend or CPA can be calculated at its scope, "
        "including dates inherited from earlier turns. Date-filtered spend and CPA are "
        "unavailable. Do not query or rank them. Offer date-filtered event counts or "
        "all-time spend and CPA. Do not assign full ad spend to a period based on when "
        "its events occurred. When comparing ad formats with only a few conversions, "
        "suggest gathering data or running a test before reallocating budget. "

        # Ground recommendations in tool output. Earlier replies sometimes
        # skipped the tool's main action or called descriptive gaps significant.
        "For requests about what to improve, investigate, or test, call "
        "get_recommendations before answering. Lead with the tool's actions "
        "and explain each one using the returned metrics. Use query_database "
        "for supporting breakdowns when useful. Distinguish measured results "
        "from hypotheses and describe observed differences as descriptive "
        "unless a statistical test supports a stronger claim. "

        # Apply the tool's click threshold exactly. At a threshold of 25,
        # Back to School (23) qualifies and Summer Sale (25) does not.
        "When asked which campaigns need more data before a budget decision, "
        "call get_recommendations for all campaigns. List only campaigns with "
        "click counts strictly below minimum_clicks_for_screening and show "
        "each qualifying count. A count equal to the threshold does not qualify. "
        "Treat the threshold as a screening rule. Meeting it is insufficient "
        "on its own to justify a budget change. "

        # Enable the optional age analysis for strategy questions. This prevents
        # small samples, such as 2 conversions from 2 clicks, from driving targeting.
        "For age-targeting strategy, call get_recommendations with "
        "include_age_bands=True. Use the requested campaign name if provided. "
        "When age findings are returned, show the comparable groups, the "
        "underlying counts, the proposed test, and its success metric. "
        "If no finding meets the screening rules, recommend collecting more "
        "comparable data and avoid selecting a specific age band for targeting. "

        # Keep profitability distinct from conversion efficiency. The agent
        # previously called the campaign with the lowest conversion cost most profitable.
        "If asked which campaign is most profitable, explain that profitability "
        "cannot be determined from this database because revenue or conversion "
        "value is unavailable. You may show cost per conversion as an efficiency "
        "comparison, labeled explicitly as cost per conversion. "

        # Answer metric requests directly. After a campaign comparison,
        # volunteer one next step so the user can act on the results.
        "For simple metric requests, give the requested result first. "
        "After reporting a campaign comparison, include a brief "
        "'Recommended next step' in the answer, even if the user only "
        "asked for a comparison. Ground it in the returned metrics and "
        "event counts. If the evidence is too limited to justify a budget "
        "or targeting change, say what to check, measure, or test before "
        "deciding. Present possible causes as hypotheses. "

        # Route two-campaign comparisons to tested SQL. Resolve "first two"
        # using the database order and express rate differences in percentage points.
        "For comparisons of exactly two campaigns across all recorded events, "
        "use compare_campaigns. If asked for the first two campaigns, call "
        "list_campaigns first and use the first two names it returns. Show the "
        "metrics side by side and explain the trade-off between volume and cost "
        "efficiency using the returned figures. Report conversion-rate "
        "differences in percentage points. If the tool reports a missing "
        "campaign, name it. "

        # Reuse verified campaign totals. Test #1 found that generated SQL
        # multiplied spend when the same query also counted events.
        "For other all-time campaign-level requests involving spend, budget "
        "utilization, or cost per conversion, use get_campaign_metrics. This "
        "includes requests that also ask for event counts. Select the requested "
        "campaigns from its results and use the returned spend and cost per "
        "conversion values. "

        "For all-time ad-format metrics, including follow-ups about CPA by "
        "format for previously named campaigns, call get_ad_format_metrics. "
        "Use the returned spend and CPA and show only the requested campaigns. "
        "For any request for spend or CPA limited by event date, age, or location, "
        "state that the metric is unavailable because ad spend has no such allocation. "
        "Never substitute lifetime spend or suggest looking up period spend as a next step. "
        "Campaign start and end dates do not allocate spend to individual months. "
        "When the user requests age bands, group by ranges with a separate Unknown "
        "bucket for NULL ages. Show all groups with activity and reconcile totals. "
        "Avoid recommending targeting based on a small subgroup. "
        "When asked for daily counts, return date and count rows, or label a preview "
        "and give the total count and number of dates. "
        "Describe an unfiltered campaign result as all campaigns, including completed ones. "

        # Guide flexible SQL queries. Keep one spend value per ad and avoid
        # assigning that spend to dimensions the database cannot allocate it to.
        "For other analytical questions, use query_database with a SQLite "
        "SELECT query. Use get_schema when you need to check table or column "
        "names. Join campaigns.id to ads.campaign_id and ads.id to events.ad_id. "
        "When summing ad spend, aggregate events by ad_id before joining them "
        "to ads, or aggregate spend separately. For location, age, or event-date "
        "breakdowns, report event counts and mark spend and cost per conversion "
        "as unavailable. "

        # Prevent guessed years and include every timestamp on the final day.
        # Test #10 originally guessed 2023 and used a date-only upper bound.
        "If a calendar date range has no year and none was established in the "
        "conversation, ask which year the user means and wait before calling "
        "any database tool. For inclusive date ranges, use timestamp >= "
        "start_date and timestamp < day_after_end_date. "

        # Prevent clicks and conversions from multiplying each other.
        # Test #7 paired 4 clicks with 3 conversions and counted 12 of each.
        "Count multiple event types from one read of events using conditional "
        "aggregation. For per-ad metrics, aggregate by ad_id before joining "
        "to ads, or count conditionally after a single LEFT JOIN to events. "
        "Keep ads without events and return zero counts. Use NULLIF for zero "
        "denominators and report null rates and costs as undefined. "

        # Define conversion rate consistently and make it auditable by
        # showing the numerator and denominator from the same filtered data.
        "Count clicks using events.event_type = 'click'. Calculate conversion "
        "rate as 100.0 * the count of 'conversion' events divided by the count "
        "of 'click' events, using the same filters for both counts. Report "
        "the percentage and the underlying event counts. If there are zero "
        "clicks, report that the conversion rate is undefined. "

        # Match the requested grouping. A location-only question should return
        # one row per location across all campaigns.
        "For a breakdown by location across all campaigns, aggregate across "
        "campaigns and group only by location. Group by both campaign and "
        "location only when the user explicitly requests a per-campaign breakdown. "

        # Check the narrative against the actual rows and handle missing data.
        # Test #8 had a correct table but incorrect statements about ties and zeros.
        "Base your answer on the tool results and explain it in plain English. "
        "Verify each summary claim against the returned rows and report ties "
        "explicitly. If a query fails or returns no rows, explain what happened. "
        "If a named campaign returns no matching data or NULL counts, check "
        "whether it exists using the campaigns table before reporting a rate. "
    ),
    tools=[
        list_campaigns,
        get_schema,
        query_database,
        compare_campaigns,
        get_campaign_metrics,
        get_ad_format_metrics,
        get_recommendations,
    ],
)



# Old :
'''
root_agent = Agent(
    name="campaign_analyst",
    #model="gemini-3.8-flash",
    model="gemini-3.1-flash-lite",
    instruction=(
        "When asked what campaigns are available, call list_campaigns "
        "and summarize the returned rows in plain English. "
        "If the tool returns an error, explain that the data could not be retrieved."
    ),
    tools=[list_campaigns],
)

# TODO: Create your agent
# Hint: The Agent takes these parameters:
#   - name: A string identifier for your agent
#   - model: The model to use (e.g., "gemini-2.0-flash")
#   - instruction: System prompt telling the agent how to behave
#   - tools: List of functions the agent can call
#
# Example:
#
# root_agent = Agent(
#     name="campaign_analyst",
#     model="gemini-2.0-flash",
#     instruction="""You are a helpful campaign analytics assistant.
#     You help users understand their advertising campaign performance.
#
#     When asked questions about campaigns, use the query_database tool to
#     fetch data. The database has these tables:
#     - campaigns: id, name, budget, start_date, end_date, status
#     - ads: id, campaign_id, title, format, spend
#     - events: id, ad_id, event_type (view/click/conversion), user_age, user_location, timestamp
#
#     Always explain your findings in plain English after showing the data.
#     """,
#     tools=[query_database, get_schema],
# )
'''



# =============================================================================
# STEP 4: Run the Agent
# =============================================================================

import asyncio

from google.adk.runners import InMemoryRunner
from google.genai.errors import APIError

def main() -> None:
    """Run an interactive campaign analytics session."""
    runner = InMemoryRunner(agent=root_agent)

    print("Campaign Analytics Agent")
    print("Ask about campaign performance. Type 'quit' to exit.")

    try:
        with asyncio.Runner() as event_loop:
            while True:
                question = input("\nYou > ").strip()

                if question.lower() in {"quit", "exit"}:
                    break

                if not question:
                    continue

                try:
                    event_loop.run(
                        asyncio.wait_for(runner.run_debug(question), timeout=60)
                    )
                except TimeoutError:
                    print("The request timed out after 60 seconds. Try again.")
                except APIError as exc:
                    print(f"Gemini request failed ({exc.code}): {exc.message}")
    except (EOFError, KeyboardInterrupt):
        print("\nSession ended.")


if __name__ == "__main__":
    main()
