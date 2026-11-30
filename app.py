"""Streamlit chat for the campaign analytics agent."""
import asyncio
from contextlib import closing, nullcontext
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from html import escape
import json
import re
import sqlite3
from pathlib import Path
from threading import Lock
from uuid import uuid4

import altair as alt
import streamlit as st
from streamlit.components.v1 import html as component_html
from google.adk.runners import InMemoryRunner
from google.genai import types
from google.genai.errors import APIError

from agent import get_campaign_metrics, list_campaigns, root_agent, run_query

APP_NAME = "campaign_analytics_web"
CHAT_TITLE_MARKER = "<<<CHAT_TITLE>>>"
CHAT_TITLE_INSTRUCTIONS = (
    "On the first line, write <<<CHAT_TITLE>>> followed by a short title "
    "summarizing the user's first question. Keep important campaign names "
    "and use a phrase of at most six words. Then answer on the next line."
)
FOLLOW_UP_MARKER = "<<<FOLLOW_UPS>>>"
FOLLOW_UP_INSTRUCTIONS = (
    "Answer the user's question normally. For a campaign comparison, make any "
    "recommended next step specific and support it with observed event counts. "
    "Then, optionally append a final line "
    'in this format: <<<FOLLOW_UPS>>> ["Question one?", "Question two?"]. '
    "Include at most two short questions grounded in the latest answer or tool "
    "results. Each must investigate a specific finding or support a decision "
    "with the available data. Name the campaign or metric it refers to. "
    "If the answer recommends an investigation, make the first question "
    "run that investigation when the data supports it. After comparing "
    "two campaigns by cost per conversion, a useful example is asking for "
    "cost per conversion by ad format for those two named campaigns. "
    "Age or location breakdowns can use event counts and rates only. "
    "Write each question exactly as the user would ask the assistant. Use "
    "direct questions such as 'Can you show me the conversion rate by format?' "
    "and 'Which ads drove the most spend?' Avoid assistant offers such as "
    "'Would you like to see...?' and ambiguous pronouns such as 'we'. "
    "Avoid repeating questions already answered. Omit the line for simple "
    "lookups, clarification requests, or when no useful next step exists."
)
SUGGESTED_QUESTIONS = (
    "Show budget, total spend, clicks, and conversions for every campaign.",
    "Compare Summer Sale and Back to School.",
    "Which campaign has the lowest cost per conversion?",
    "Compare clicks and conversions by age band and ad format.",
    "Which locations recorded the most conversions?",
    "How many clicks and conversions were recorded in October 2025?",
    "What do you recommend for Summer Sale?",
)


COMPARISON_METRICS = (
    ("Budget", "budget", "${:,.2f}"),
    ("Total spend", "spend", "${:,.2f}"),
    ("Views", "views", "{:,}"),
    ("Clicks", "clicks", "{:,}"),
    ("Conversions", "conversions", "{:,}"),
    ("Conversion rate", "conversion_rate_pct", "{:.2f}%"),
    ("Cost per conversion", "cost_per_conversion", "${:,.2f}"),
)


@dataclass
class Conversation:
    title: str = ""
    messages: list[tuple[str, str]] = field(default_factory=list)
    follow_ups: list[str] = field(default_factory=list)
    session_id: str | None = None

    def add_question(self, prompt: str) -> None:
        if not self.title:
            title = re.sub(r"^(compare|show me|show|what do you recommend for)\s+", "", " ".join(prompt.split()), flags=re.I)
            title = title.rstrip("?.!") or "New chat"
            self.title = title if len(title) <= 48 else title[:47].rstrip() + "…"
        self.follow_ups = []
        self.messages.append(("user", prompt))


def open_chat_store() -> sqlite3.Connection:
    """Open local chat storage separately from the campaign database."""
    folder = Path.home() / ".campaign_analytics"
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "chats.sqlite3")
    connection.execute(
        "CREATE TABLE IF NOT EXISTS chat_history (workspace TEXT PRIMARY KEY, snapshot TEXT NOT NULL)"
    )
    return connection


def load_chats(workspace: str) -> tuple[str, dict[str, Conversation]]:
    with closing(open_chat_store()) as connection:
        row = connection.execute(
            "SELECT snapshot FROM chat_history WHERE workspace = ?", (workspace,)
        ).fetchone()
    if row:
        snapshot = json.loads(row[0])
        chats = {
            chat_id: Conversation(**chat)
            for chat_id, chat in snapshot["chats"].items()
        }
        return snapshot["active_chat"], chats
    chat_id = uuid4().hex
    return chat_id, {chat_id: Conversation()}


def save_chats(state) -> None:
    snapshot = {
        "active_chat": state.active_conversation,
        "chats": {
            chat_id: {
                "title": chat.title,
                "messages": chat.messages,
                "follow_ups": chat.follow_ups,
            }
            for chat_id, chat in state.conversations.items()
        },
    }
    try:
        with closing(open_chat_store()) as connection, connection:
            connection.execute(
                """
                INSERT INTO chat_history (workspace, snapshot) VALUES (?, ?)
                ON CONFLICT(workspace) DO UPDATE SET snapshot = excluded.snapshot
                """,
                (state.workspace_id, json.dumps(snapshot, ensure_ascii=False)),
            )
    except (OSError, sqlite3.Error):
        st.warning("Chat history could not be saved on this device.")


async def ask_agent(state, conversation: Conversation, prompt: str) -> str:
    """Create a session on the first turn and reuse it for follow-ups."""
    runner = state.runner
    restoring = conversation.session_id is None and len(conversation.messages) > 1
    if conversation.session_id is None:
        session = await runner.session_service.create_session(
            app_name=APP_NAME, user_id=state.user_id
        )
        conversation.session_id = session.id

    parts = [types.Part(text=prompt), types.Part(text=FOLLOW_UP_INSTRUCTIONS)]
    if restoring:
        history = json.dumps(conversation.messages[:-1], ensure_ascii=False)
        parts.append(types.Part(text=(
            "Earlier chat transcript for context only. Answer the current user question.\n"
            + history
        )))
    if len(conversation.messages) == 1:
        parts.append(types.Part(text=CHAT_TITLE_INSTRUCTIONS))
    message = types.Content(role="user", parts=parts)
    responses = []
    async for event in runner.run_async(
        user_id=state.user_id,
        session_id=conversation.session_id,
        new_message=message,
    ):
        if event.is_final_response() and event.content:
            responses.extend(
                part.text for part in (event.content.parts or [])
                if part.text and not getattr(part, "thought", False)
            )
    return "\n".join(responses) or "The agent returned no text. Try rephrasing."


def split_chat_title(response: str) -> tuple[str, str]:
    """Read the optional title without displaying it in the chat."""
    first, separator, answer = response.lstrip().partition("\n")
    if not separator or not first.startswith(CHAT_TITLE_MARKER) or not answer.strip():
        return response, ""
    title = first.removeprefix(CHAT_TITLE_MARKER).strip().strip('"')
    return answer.lstrip(), title if 0 < len(title) <= 52 else ""


def split_follow_ups(response: str) -> tuple[str, list[str]]:
    """Extract the optional final line without exposing it in the chat."""
    answer, separator, metadata = response.rpartition("\n" + FOLLOW_UP_MARKER)
    if not separator or not answer.strip():
        return response, []

    try:
        candidates = json.loads(metadata)
    except ValueError:
        return answer.rstrip(), []
    if not isinstance(candidates, list):
        return answer.rstrip(), []

    questions = []
    for candidate in candidates:
        if isinstance(candidate, str):
            question = re.sub(
                r"^Would you like(?: me to show you| to see)\s+",
                "Can you show me ",
                candidate.strip(),
                flags=re.I,
            )
            if 0 < len(question) <= 140 and question.endswith("?") and question not in questions:
                questions.append(question)
    return answer.rstrip(), questions[:2]


def comparison_table(campaigns: list[dict]) -> dict[str, list[str]]:
    """Show one column per selected campaign."""
    table = {"Metric": [label for label, _, _ in COMPARISON_METRICS]}
    for campaign in campaigns:
        table[f"Campaign · {campaign['name']}"] = [
            pattern.format(campaign[key]) if campaign[key] is not None else "Undefined"
            for _, key, pattern in COMPARISON_METRICS
        ]
    return table


def show_campaign_comparison() -> None:
    """Compare any number of campaigns using the shared campaign metrics."""
    try:
        result = get_campaign_metrics()
    except (OSError, sqlite3.Error):
        st.error("Could not read the campaign database.")
        return
    if "error" in result:
        st.error("Could not load campaign metrics.")
        return
    by_name = {row["name"]: row for row in result["campaigns"]}
    if not by_name:
        st.info("No campaigns are available.")
        return

    state = st.session_state
    if "comparison_slots" not in state:
        state.comparison_slots = [
            (uuid4().hex, name) for name in list(by_name)[:2]
        ]
    slots = state.comparison_slots
    selected = {name for _, name in slots}
    for start in range(0, len(slots), 2):
        row = st.columns([5, 5, 2], gap="small")
        for offset, (slot_id, name) in enumerate(slots[start:start + 2]):
            options = [option for option in by_name if option == name or option not in selected]
            with row[offset]:
                if options:
                    value = st.selectbox(
                        f"Campaign {start + offset + 1}",
                        options,
                        index=options.index(name) if name in options else 0,
                        key=f"comparison_campaign_{slot_id}",
                    )
                    if value != name:
                        slots[start + offset] = (slot_id, value)
                        st.rerun()
                if st.button("Remove", key=f"comparison_remove_{slot_id}", help=f"Remove {name}"):
                    state.comparison_slots = [(key, item) for key, item in slots if key != slot_id]
                    st.rerun()
        if start + 2 >= len(slots):
            with row[2]:
                add = st.button("+", key="add_comparison_campaign", help="Add campaign",
                                disabled=all(name in selected for name in by_name))
                if add:
                    name = next(name for name in by_name if name not in selected)
                    slots.append((uuid4().hex, name))
                    st.rerun()

    if not slots:
        if st.button("+ Add campaign"):
            slots.append((uuid4().hex, next(iter(by_name))))
            st.rerun()
        return

    campaigns = [by_name[name] for _, name in slots if name in by_name]
    if campaigns:
        st.dataframe(comparison_table(campaigns), hide_index=True, use_container_width=True)
        show_comparison_chart(campaigns, list(by_name.values()))


def comparison_reference(campaigns: list[dict], key: str) -> tuple[float | None, str]:
    """Use a portfolio-wide ratio for rates and a campaign mean for totals."""
    if key == "conversion_rate_pct":
        clicks = sum(row["clicks"] for row in campaigns)
        rate = 100 * sum(row["conversions"] for row in campaigns) / clicks if clicks else None
        return rate, "All-campaign conversion rate"
    if key == "cost_per_conversion":
        conversions = sum(row["conversions"] for row in campaigns)
        spend = sum(row["spend"] or 0 for row in campaigns)
        return (spend / conversions if conversions else None), "All-campaign cost per conversion"
    values = [row[key] for row in campaigns if row[key] is not None]
    return (sum(values) / len(values) if values else None), "Average across all campaigns"


def show_comparison_chart(campaigns: list[dict], all_campaigns: list[dict]) -> None:
    """Plot one bar per defined campaign value and a portfolio reference."""
    formats = {label: (key, pattern) for label, key, pattern in COMPARISON_METRICS}
    label = st.selectbox("Metric to chart", list(formats), index=4)
    key, pattern = formats[label]
    reference, reference_label = comparison_reference(all_campaigns, key)
    values = [row[key] for row in campaigns if row[key] is not None]
    upper = max(1, reference or 0, *values)
    reference_line = (
        f'<span class="comparison-reference" style="left:{100 * reference / upper:.4f}%"></span>'
        if reference is not None else ""
    )
    palette = ("#00796b", "#335ea8", "#8055a5", "#ae5719", "#26697e")

    # Each campaign owns a separate grid row, with a shared scale across tracks.
    rows = []
    for index, campaign in enumerate(campaigns):
        name = escape(campaign["name"], quote=True)
        value = campaign[key]
        formatted = escape(pattern.format(value)) if value is not None else "Undefined"
        bar = ""
        if value is not None:
            width = 100 * value / upper
            color = palette[index % len(palette)]
            bar = f'<span class="comparison-fill" style="width:{width:.4f}%;background:{color}"></span>'
        rows.append(
            f'<div class="comparison-bar-row"><span title="{name}">{name}</span>'
            f'<div class="comparison-track" aria-hidden="true">{bar}{reference_line}</div>'
            f'<span class="comparison-value">{formatted}</span></div>'
        )
    styles = """
<style>
.comparison-bars { display: grid; gap: .55rem; margin: .25rem 0 .65rem; }
.comparison-bar-row {
    display: grid;
    grid-template-columns: minmax(0, 9rem) minmax(1.5rem, 1fr) minmax(0, 5.5rem);
    align-items: center;
    gap: .55rem;
    min-height: 1.9rem;
    font-size: .85rem;
    overflow-wrap: anywhere;
}
.comparison-track {
    position: relative;
    height: 1.1rem;
    background: rgba(127, 127, 127, .14);
    border-radius: .2rem;
}
.comparison-fill { display: block; height: 100%; border-radius: .2rem; }
.comparison-reference {
    position: absolute;
    top: -.24rem;
    bottom: -.24rem;
    border-left: 2px dashed currentColor;
    filter: drop-shadow(0 0 1px gray);
}
.comparison-value { text-align: right; font-variant-numeric: tabular-nums; }
</style>
"""
    st.markdown(
        f'{styles.strip()}\n<div class="comparison-bars" role="group" aria-label="{escape(label)}">'
        + "".join(rows) + "</div>",
        unsafe_allow_html=True,
    )
    if reference is not None:
        reference_value = f"{reference:,.1f}" if pattern == "{:,}" else pattern.format(reference)
        st.caption(f"Dashed marker · {reference_label}: {reference_value}")


def show_campaign_overview() -> None:
    """Display the same all-campaign metrics used by the agent."""
    try:
        result = get_campaign_metrics()
    except (OSError, sqlite3.Error):
        st.error("Could not read the campaign database.")
        return
    if "error" in result:
        st.error("Could not load campaign metrics.")
        return
    rows = []
    for campaign in result["campaigns"]:
        row = {"Campaign": campaign["name"]}
        for label, key, pattern in COMPARISON_METRICS:
            value = campaign[key]
            row[label] = pattern.format(value) if value is not None else "Undefined"
        rows.append(row)
    if rows:
        st.dataframe(rows, hide_index=True)
    else:
        st.info("No campaigns are available.")


def daily_event_counts(campaign: str | None) -> list[dict]:
    """Return daily event totals for the selected campaign or all campaigns."""
    return run_query("""
        SELECT date(e.timestamp) AS day,
               COUNT(CASE WHEN e.event_type = 'view' THEN 1 END) AS views,
               COUNT(CASE WHEN e.event_type = 'click' THEN 1 END) AS clicks,
               COUNT(CASE WHEN e.event_type = 'conversion' THEN 1 END) AS conversions
        FROM events e
        JOIN ads a ON a.id = e.ad_id
        JOIN campaigns c ON c.id = a.campaign_id
        WHERE (? IS NULL OR c.name = ?)
          AND date(e.timestamp) IS NOT NULL
          AND e.event_type IN ('view', 'click', 'conversion')
        GROUP BY day
        ORDER BY day
    """, (campaign, campaign))


def trend_points(daily: dict[date, int], weekly: bool) -> list[dict]:
    """Build chart points and break the line across gaps in the records."""
    periods: dict[date, list[int]] = {}
    for day, count in sorted(daily.items()):
        period = day - timedelta(days=day.weekday()) if weekly else day
        periods.setdefault(period, []).append(count)
    points = []
    previous = None
    segment = 0
    step = timedelta(days=7 if weekly else 1)
    for period, counts in periods.items():
        if previous is not None and period - previous != step:
            segment += 1
        points.append({
            "Date": period.isoformat(),
            "Events": sum(counts),
            "Days recorded": len(counts),
            "Segment": segment,
        })
        previous = period
    return points


def historical_trends(history: list[dict], weekly: bool) -> list[dict]:
    """Smooth consecutive periods and fit a line against elapsed calendar days."""
    window = 4 if weekly else 7
    moving_label = f"{window}-{'week' if weekly else 'day'} moving average"
    trends = []
    for index in range(window - 1, len(history)):
        periods = history[index - window + 1:index + 1]
        if periods[0]["Segment"] == periods[-1]["Segment"]:
            trends.append({
                **periods[-1],
                "Events": sum(point["Events"] for point in periods) / window,
                "Trend": moving_label,
            })

    if len(history) >= 2:
        start = date.fromisoformat(history[0]["Date"])
        elapsed = [(date.fromisoformat(point["Date"]) - start).days for point in history]
        mean_x = sum(elapsed) / len(elapsed)
        mean_y = sum(point["Events"] for point in history) / len(history)
        slope = sum(
            (x - mean_x) * (point["Events"] - mean_y)
            for x, point in zip(elapsed, history)
        ) / sum((x - mean_x) ** 2 for x in elapsed)
        for index in (0, -1):
            trends.append({
                "Date": history[index]["Date"],
                "Events": mean_y + slope * (elapsed[index] - mean_x),
                "Segment": 0,
                "Trend": "Linear trend",
            })
    return trends


FORECAST_MODELS = {
    "Damped linear trend": "Fits an OLS trend and gradually tapers the slope.",
    "Linear regression (OLS)": "Fits an OLS trend and extends the same slope.",
    "Simple exponential smoothing": "Weights recent observations more heavily and projects the resulting level.",
    "Recent average": "Projects the mean of the most recent recorded periods.",
    "Ridge autoregression": "Predicts from the previous period with a penalty that shrinks the slope. Requires 13 consecutive recorded periods.",
}


def ridge_forecast(
    history: list[dict], last: date, end: date, step: timedelta, horizon: int
) -> tuple[list[dict], str, int]:
    """Train on the latest uninterrupted run and forecast recursively."""
    recorded = {date.fromisoformat(point["Date"]): point["Events"] for point in history}
    values = []
    day = end
    while day in recorded:
        values.append(recorded[day])
        day -= step
    values.reverse()

    if len(values) < 13:
        return [], "", 0
    previous, target = values[:-1], values[1:]
    mean_x = sum(previous) / len(previous)
    mean_y = sum(target) / len(target)
    slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(previous, target)) / (
        sum((x - mean_x) ** 2 for x in previous) + 10
    )
    # Bound the feedback so a long recursive forecast cannot diverge.
    slope = min(0.95, max(-0.95, slope))

    observations = len(values)
    forecast = []
    for offset in range(1, (last - end) // step + horizon + 1):
        day = end + offset * step
        values.append(max(0.0, mean_y + slope * (values[-1] - mean_x)))
        if day > last:
            forecast.append({"Date": day.isoformat(), "Events": values[-1]})
    return forecast, "Ridge autoregression", observations


def forecast_activity(
    history: list[dict], weekly: bool, selected_model: str = "Damped linear trend"
) -> tuple[list[dict], str, int]:
    """Forecast recorded activity using the selected model or a recent mean."""
    if not history:
        return [], "", 0
    last = date.fromisoformat(history[-1]["Date"])
    step = timedelta(days=7 if weekly else 1)
    lookback = 8 if weekly else 56
    horizon = 8 if weekly else 32
    # The latest weekly bucket may end partway through the week.
    end = last - step if weekly else last
    if selected_model == "Ridge autoregression":
        forecast = ridge_forecast(history, last, end, step, horizon)
        if forecast[0]:
            return forecast
    recent = [
        ((date.fromisoformat(point["Date"]) - end) // step, point["Events"])
        for point in history
        if end - (lookback - 1) * step <= date.fromisoformat(point["Date"]) <= end
    ]
    baseline = [(x, y) for x, y in recent if x > -(4 if weekly else 28)]
    slope = 0.0
    damping = 1.0
    enough_history = len(recent) >= (4 if weekly else 14)
    if selected_model == "Simple exponential smoothing" and enough_history:
        level = recent[0][1]
        alpha = 0.3
        for _, value in recent[1:]:
            level = alpha * value + (1 - alpha) * level
        model = selected_model
        periods = len(recent)
    elif selected_model in {"Damped linear trend", "Linear regression (OLS)"} and enough_history:
        x_mean = sum(x for x, _ in recent) / len(recent)
        y_mean = sum(y for _, y in recent) / len(recent)
        slope = sum((x - x_mean) * (y - y_mean) for x, y in recent) / sum(
            (x - x_mean) ** 2 for x, _ in recent
        )
        level = y_mean - slope * x_mean
        damping = 0.85 if selected_model == "Damped linear trend" else 1.0
        model = selected_model
        periods = len(recent)
    elif len(baseline) >= (2 if weekly else 7):
        level = sum(y for _, y in baseline) / len(baseline)
        model = "Recent average"
        periods = len(baseline)
    else:
        return [], "", 0

    forecast = []
    fit_gap = (last - end) // step
    damped_steps = damping if fit_gap else 0.0
    for offset in range(1, horizon + 1):
        damped_steps += damping ** (offset + fit_gap)
        forecast.append({
            "Date": (last + offset * step).isoformat(),
            "Events": max(0, level + slope * damped_steps),
        })
    return forecast, model, periods


def show_time_series() -> None:
    """Show recorded activity and a conditional baseline outlook."""
    try:
        campaigns = list_campaigns()
        if campaigns and "error" in campaigns[0]:
            st.error("Could not load campaigns.")
            return
        statuses = {row["name"]: row["status"] for row in campaigns}
        campaign = st.selectbox(
            "Campaign", [None, *statuses],
            format_func=lambda name: "All campaigns" if name is None else name,
            key="time_series_campaign",
        )
        metric = st.selectbox("Metric", ["Views", "Clicks", "Conversions"], key="time_series_metric")
        aggregation = st.radio("Group by", ["Day", "Week"], index=1, horizontal=True)
        rows = daily_event_counts(campaign)
    except (OSError, sqlite3.Error):
        st.error("Could not read the campaign database.")
        return
    if rows and "error" in rows[0]:
        st.error("Could not load time series.")
        return
    if not rows:
        st.info("No dated events are available for this selection.")
        return

    daily = {date.fromisoformat(row["day"]): row[metric.lower()] for row in rows}
    weekly = aggregation == "Week"
    history = trend_points(daily, weekly)
    axis = alt.X("Date:T", title="Week starting Monday" if weekly else "Date")
    counts = alt.Y("Events:Q", title=f"{metric} per {aggregation.lower()}", scale=alt.Scale(zero=True))
    historical = alt.Chart(alt.Data(values=history)).mark_line(
        color="#00796B", point=True
    ).encode(
        x=axis, y=counts, detail="Segment:N",
        tooltip=[alt.Tooltip("Date:T", format="%d %b %Y"), "Events:Q", "Days recorded:Q"],
    )

    default_forecast = forecast_activity(history, weekly)
    recommended_model = default_forecast[1] or "Damped linear trend"
    model_options = list(FORECAST_MODELS)
    selected_model = st.selectbox(
        "Forecast model",
        model_options,
        index=model_options.index(recommended_model),
        format_func=lambda model: (
            f"{model} (recommended default)"
            if default_forecast[1] and model == recommended_model else model
        ),
        key=f"forecast_model_{json.dumps([campaign, metric, aggregation])}",
    )
    st.caption(FORECAST_MODELS[selected_model])
    forecast, forecast_model, forecast_periods = (
        default_forecast if selected_model == recommended_model
        else forecast_activity(history, weekly, selected_model)
    )
    if forecast:
        projected = alt.Chart(alt.Data(values=forecast)).mark_line(
            color="#D45B12", strokeDash=[6, 4], strokeWidth=3,
            point=alt.OverlayMarkDef(color="#D45B12", filled=True, size=45)
        ).encode(
            x=axis, y=counts,
            tooltip=[alt.Tooltip("Date:T", format="%d %b %Y"),
                     alt.Tooltip("Events:Q", title="Forecast", format=".1f")],
        )
        chart = historical + projected
    else:
        chart = historical

    trends = historical_trends(history, weekly)
    if trends:
        moving_label = "4-week moving average" if weekly else "7-day moving average"
        overlays = alt.Chart(alt.Data(values=trends)).mark_line(
            strokeWidth=2, point=True
        ).encode(
            x=axis,
            y=counts,
            detail="Segment:N",
            color=alt.Color(
                "Trend:N",
                scale=alt.Scale(domain=[moving_label, "Linear trend"], range=["#7950B2", "#46A9ED"]),
                legend=alt.Legend(title=None, orient="bottom"),
            ),
            tooltip=[
                alt.Tooltip("Date:T", format="%d %b %Y"),
                "Trend:N",
                alt.Tooltip("Events:Q", format=".2f"),
            ],
        )
        chart += overlays
    if not any(point["Trend"] != "Linear trend" for point in trends):
        st.caption("Moving average unavailable for this selection. It requires a full window of consecutive recorded periods.")
    st.altair_chart(chart.properties(height=240), use_container_width=True)
    if weekly:
        st.caption("Weekly totals use recorded days only. Hover to see how many days contributed.")
    else:
        st.caption("Solid line: recorded activity. Dates with no recorded events are left as gaps.")
    if forecast:
        unit = aggregation.lower()
        total = sum(point["Events"] for point in forecast)
        st.markdown(f"**{len(forecast)}-{unit} outlook:** {total:,.1f} {metric.lower()} in total.")
        st.caption(
            f"Orange dashed line · {forecast_model}, fitted to {forecast_periods} recorded {unit}s. "
            "The outlook starts after the last recorded period."
        )
        if forecast_model != selected_model:
            st.caption(
                f"Used {forecast_model.lower()} because the selected model needs more recorded history."
            )
        if str(statuses.get(campaign, "")).casefold() == "completed":
            st.caption("Completed campaign scenario assuming it resumes at a similar activity level.")
        else:
            st.caption("The outlook assumes similar campaign conditions throughout the forecast period.")
    elif weekly:
        st.caption("Outlook unavailable. It requires at least two weeks with recorded activity in the four weeks before the latest week.")
    else:
        st.caption("Outlook unavailable. It requires at least seven days with recorded activity in the last 28 calendar days.")


ANALYSIS_TOPICS = {
    "Budget & efficiency": (
        "For {campaign}, show budget, total spend, clicks, conversions, and cost per conversion.",
        "What should I check before changing the budget for {campaign}? Use the recorded spend, budget, clicks, and conversions.",
    ),
    "Ad formats": (
        "For {campaign}, compare ad formats by views, clicks, conversions, and conversion rate. Include the event counts behind each rate.",
        "What ad-format test would you recommend for {campaign}? Compare recorded counts by format and say how I should measure the test.",
    ),
    "Audience by age": (
        "For {campaign}, show views, clicks, and conversions by age band, including unknown ages.",
        "What age-targeting test would you recommend for {campaign}, and how should I measure it? If comparable samples are too small, say what data to collect.",
    ),
    "Locations": (
        "For {campaign}, show clicks and conversions by location, with the counts behind each conversion rate.",
        "What location-level test would you recommend for {campaign}? Use recorded clicks and conversions, and explain what evidence I should collect before changing targeting.",
    ),
    "Conversion performance": (
        "For {campaign}, show views, clicks, conversions, and conversion rate by ad, including ads with no activity.",
        "What should I investigate first to improve conversions for {campaign}? Use ad-level event counts and suggest how to test the likely explanation.",
    ),
}


def analysis_prompt() -> str | None:
    """Build a chat request from the selected campaign and analysis topic."""
    try:
        rows = list_campaigns()
    except (OSError, sqlite3.Error):
        st.error("Could not read the campaign database.")
        return None
    if rows and "error" in rows[0]:
        st.error("Could not load campaigns.")
        return None
    names = list(dict.fromkeys(row["name"] for row in rows))
    if not names:
        st.info("No campaigns are available.")
        return None
    name = st.selectbox(
        "Campaign",
        [None, *names],
        format_func=lambda name: "All campaigns" if name is None else name,
        key="recommendation_campaign",
    )
    topic = st.selectbox("Analysis topic", list(ANALYSIS_TOPICS))
    analysis, recommendation = ANALYSIS_TOPICS[topic]
    if st.button("Run analysis", key="run_analysis"):
        template = analysis
    elif st.button("Ask for recommendations", key="ask_recommendations"):
        template = recommendation
    else:
        return None

    prompt = template.format(campaign=name if name is not None else "all campaigns")
    if name is None:
        prompt += " Show results separately for each campaign."
    return prompt


def delete_chat(state, chat_id: str) -> None:
    """Remove the chat and its in-memory agent session."""
    chat = state.conversations[chat_id]
    if chat.session_id is not None:
        state.event_loop.run(
            state.runner.session_service.delete_session(
                app_name=APP_NAME, user_id=state.user_id, session_id=chat.session_id
            )
        )
    del state.conversations[chat_id]
    if state.active_conversation == chat_id:
        if not state.conversations:
            state.conversations[uuid4().hex] = Conversation()
        state.active_conversation = next(reversed(state.conversations))


state = st.session_state
if "agent_request_lock" not in state:
    state.agent_request_lock = Lock()
request_lock = state.agent_request_lock
active_tool = state.get("campaign_panel")
open_panel = active_tool if active_tool != "Campaign analyses" else None
st.set_page_config(
    page_title="Campaign Analytics",
    initial_sidebar_state="collapsed",
    layout="wide" if open_panel else "centered",
)

# Reduce the sidebar's top inset while leaving room for its collapse control.
st.markdown(
    '<style>[data-testid="stSidebarContent"] [data-testid="stSidebarUserContent"] '
    '{padding-top: 1rem;}</style>',
    unsafe_allow_html=True,
)

workspace_id = st.query_params.get("chat_workspace", "")
if not re.fullmatch(r"[0-9a-f]{32}", workspace_id):
    workspace_id = uuid4().hex
    st.query_params["chat_workspace"] = workspace_id

if state.get("workspace_id") != workspace_id:
    state.workspace_id = workspace_id
    try:
        state.active_conversation, state.conversations = load_chats(workspace_id)
    except (OSError, sqlite3.Error):
        st.warning("Saved chats could not be loaded.")
        state.active_conversation = uuid4().hex
        state.conversations = {state.active_conversation: Conversation()}
    state.runner = InMemoryRunner(agent=root_agent, app_name=APP_NAME)
    state.user_id = uuid4().hex
    state.event_loop = asyncio.Runner()

active_id = state.active_conversation
conversation = state.conversations[active_id]

with st.sidebar:
    st.header("Chats")
    st.markdown(
        """<style>
        [class*="st-key-chat_delete_"] button,
        [class*="st-key-chat_delete_"] button span { color: #c93847; }
        [class*="st-key-chat_delete_"] button:hover { border-color: #c93847; }
        [class*="st-key-chat_current_"] button {
            background-color: rgba(127, 127, 127, .18);
            border-color: rgba(127, 127, 127, .65);
            box-shadow: inset 3px 0 0 #737373;
        }
        [class*="st-key-chat_current_"] button p { font-weight: 650; }
        [class*="st-key-chat_current_"] button:hover {
            background-color: rgba(127, 127, 127, .26);
            border-color: #737373;
            color: inherit;
        }
        </style>""",
        unsafe_allow_html=True,
    )
    for chat_id, chat in reversed(list(state.conversations.items())):
        title = chat.title or "Untitled chat"
        chat_column, rename_column, delete_column = st.columns([5, 1, 1], gap="small")
        if chat_column.button(
            title,
            key=f"chat_current_{chat_id}" if chat_id == active_id else f"open_{chat_id}",
            use_container_width=True,
        ) and chat_id != active_id:
            state.active_conversation = chat_id
            state.pop("pending_chat_action", None)
            save_chats(state)
            st.rerun()

        if rename_column.button(
            "", icon=":material/edit:", key=f"chat_rename_{chat_id}",
            help=f"Rename {title}. Opens the name field with its text selected.",
        ):
            state.pending_chat_action = ("rename", chat_id)
            st.rerun()
        if delete_column.button(
            "", icon=":material/delete:", key=f"chat_delete_{chat_id}",
            help=f"Delete {title}. Requires confirmation.",
        ):
            state.pending_chat_action = ("delete", chat_id)
            st.rerun()

        action = state.get("pending_chat_action")
        if action == ("rename", chat_id):
            with st.container(key="chat_rename_editor"):
                with st.form(key=f"rename_form_{chat_id}"):
                    name = st.text_input("Chat name", value=title, max_chars=80)
                    st.caption("Apply this name to the chat?")
                    apply_column, cancel_column = st.columns(2)
                    apply = apply_column.form_submit_button("Apply")
                    cancel = cancel_column.form_submit_button("Cancel")
                if cancel or (apply and name.strip()):
                    if apply:
                        chat.title = name.strip()
                        save_chats(state)
                    state.pop("pending_chat_action", None)
                    st.rerun()
                if apply:
                    st.warning("Enter a chat name.")
                else:
                    component_html(
                        """<script>
                        window.parent.requestAnimationFrame(() => {
                            const input = window.parent.document.querySelector(
                                '.st-key-chat_rename_editor input'
                            );
                            if (input) {
                                input.focus();
                                input.select();
                            }
                        });
                        </script>""",
                        height=0,
                    )

        if action == ("delete", chat_id):
            st.warning(f'Delete “{title}” and its messages?')
            confirm_column, cancel_column = st.columns(2)
            if confirm_column.button("Delete", key=f"confirm_delete_{chat_id}", type="primary"):
                if not request_lock.acquire(blocking=False):
                    st.info("Wait for the current answer before deleting a chat.")
                    st.stop()
                try:
                    delete_chat(state, chat_id)
                finally:
                    request_lock.release()
                state.pop("pending_chat_action", None)
                save_chats(state)
                st.rerun()
            if cancel_column.button("Cancel", key=f"cancel_delete_{chat_id}"):
                state.pop("pending_chat_action", None)
                st.rerun()

    if st.button("+ New chat"):
        state.pop("pending_chat_action", None)
        new_id = uuid4().hex
        state.conversations[new_id] = Conversation()
        state.active_conversation = new_id
        save_chats(state)
        st.rerun()

def enable_panel_resize() -> None:
    """Attach a keyboard- and pointer-operated divider to the analytics pane."""
    component_html(
        """
        <script>
        const doc = window.parent.document;
        const storageKey = "campaign-analytics-panel-width";

        function attachDivider() {
            const panel = doc.querySelector(".st-key-comparison_panel");
            const right = panel?.closest('[data-testid="stColumn"]');
            const row = right?.closest('[data-testid="stHorizontalBlock"]');
            const left = row && Array.from(row.children).find(
                child => child !== right && child.matches('[data-testid="stColumn"]')
            );
            if (!left) return false;
            row.classList.add("analytics-split");
            if (right.querySelector(":scope > .analytics-divider")) return true;

            const divider = doc.createElement("div");
            divider.className = "analytics-divider";
            divider.tabIndex = 0;
            divider.setAttribute("role", "separator");
            divider.setAttribute("aria-label", "Resize analytics panel");
            divider.setAttribute("aria-orientation", "vertical");
            divider.setAttribute("aria-valuemin", "30");
            divider.setAttribute("aria-valuemax", "77");
            right.append(divider);

            let share = 40;
            try { share = Number(window.parent.sessionStorage.getItem(storageKey)) || 40; }
            catch {}
            function setWidth(value) {
                share = Math.max(30, Math.min(77, Math.round(value)));
                row.style.setProperty("--analytics-right", share + "%");
                divider.setAttribute("aria-valuenow", share);
            }
            function saveWidth() {
                try { window.parent.sessionStorage.setItem(storageKey, share); }
                catch {}
            }
            setWidth(share);

            let drag;
            divider.addEventListener("pointerdown", event => {
                if (event.button !== 0) return;
                drag = { x: event.clientX, share, id: event.pointerId };
                divider.setPointerCapture(event.pointerId);
                event.preventDefault();
            });
            divider.addEventListener("pointermove", event => {
                if (!drag || event.pointerId !== drag.id) return;
                const available = left.getBoundingClientRect().width + right.getBoundingClientRect().width;
                if (available) setWidth(drag.share + 100 * (drag.x - event.clientX) / available);
            });
            divider.addEventListener("lostpointercapture", () => {
                drag = undefined;
                saveWidth();
            });
            divider.addEventListener("keydown", event => {
                const steps = { ArrowLeft: share + 5, ArrowRight: share - 5, Home: 30, End: 77 };
                if (!Object.hasOwn(steps, event.key)) return;
                event.preventDefault();
                setWidth(steps[event.key]);
                saveWidth();
            });
            divider.addEventListener("dblclick", () => {
                setWidth(40);
                saveWidth();
            });
            return true;
        }

        if (!attachDivider()) {
            const observer = new MutationObserver(() => {
                if (attachDivider()) observer.disconnect();
            });
            observer.observe(doc.body, { childList: true, subtree: true });
            window.addEventListener("pagehide", () => observer.disconnect(), { once: true });
        }
        </script>
        """,
        height=0,
    )


if open_panel:
    st.markdown(
        """
        <style>
        .analytics-divider { display: none; }
        @media (min-width: 900px) {
            .analytics-split {
                display: grid !important;
                grid-template-columns:
                    minmax(0, calc(100% - var(--analytics-right, 40%) - 2rem))
                    minmax(0, var(--analytics-right, 40%));
                gap: 2rem !important;
            }
            .analytics-split > [data-testid="stColumn"] {
                width: 100% !important;
                min-width: 0 !important;
                overflow: visible;
            }
            .analytics-divider {
                display: flex;
                position: absolute;
                top: 0;
                bottom: 0;
                left: -1.625rem;
                width: 1.25rem;
                align-items: center;
                justify-content: center;
                cursor: col-resize;
                touch-action: none;
                z-index: 2;
            }
            .analytics-divider::after {
                content: "";
                position: absolute;
                top: 0;
                bottom: 0;
                width: 2px;
                border-radius: 2px;
                background: currentColor;
                opacity: 0.22;
            }
            .analytics-divider:hover::after,
            .analytics-divider:focus-visible::after {
                width: 4px;
                opacity: 0.6;
            }
        }
        @media (min-width: 768px) {
            [data-testid="stColumn"]:has(.st-key-comparison_panel) {
                position: sticky;
                top: 0.75rem;
                align-self: flex-start;
            }
            .st-key-comparison_panel {
                max-height: calc(100dvh - 9rem);
                overflow-y: auto;
                overscroll-behavior-y: contain;
            }
            .st-key-comparison_chat_history {
                max-height: calc(100dvh - 20rem);
                overflow-y: auto;
                overscroll-behavior-y: contain;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    enable_panel_resize()
    main_area, comparison_area = st.columns([3, 2], gap="large")
    with comparison_area:
        with st.container(key="comparison_panel"):
            st.subheader(open_panel)
            if st.button("Close panel"):
                state.campaign_panel = None
                st.rerun()
            if open_panel in {"Compare campaigns", "Campaign comparison"}:
                show_campaign_comparison()
            elif open_panel in {"Statistics & metrics", "Metrics Statistics"}:
                show_campaign_overview()
            else:
                show_time_series()
    with main_area:
        chat_history = st.container(key="comparison_chat_history")
        composer = st.container()
else:
    chat_history = nullcontext()
    composer = st.bottom if hasattr(st, "bottom") else nullcontext()

def queue_starter_question(question: str) -> None:
    state.pending_starter_prompt = question
    # Remount the expander so its browser-owned open state resets.
    state.starter_revision = state.get("starter_revision", 0) + 1


def collapse_starters_on_first_message() -> None:
    chat = state.conversations[state.active_conversation]
    if not chat.messages:
        state.starter_revision = state.get("starter_revision", 0) + 1


def reveal_chat_turn(stage: str) -> None:
    component_html(
        """
        <script>
        const showMore = __SHOW_MORE__;
        const host = window.parent;
        const doc = host.document;
        const frame = window.frameElement;
        const answer = frame?.closest('[data-testid="stChatMessage"]');
        const messages = Array.from(doc.querySelectorAll('[data-testid="stChatMessage"]'));
        const question = messages[messages.indexOf(answer) - 1];

        if (answer && question) {
            const scrollAreas = [];
            for (let node = question.parentElement; node; node = node.parentElement) {
                if (/auto|scroll/.test(host.getComputedStyle(node).overflowY)) {
                    scrollAreas.push(node);
                }
            }
            const scroller = scrollAreas.find(
                node => node.scrollHeight > node.clientHeight + 1
            ) || doc.scrollingElement;

            function visibleBounds() {
                const header = doc.querySelector('[data-testid="stHeader"]');
                const headerBottom = header?.getBoundingClientRect().bottom || 0;
                const composer = doc.querySelector('[data-testid="stChatInput"]');
                const footer = composer?.closest('[data-testid="stBottom"]') || composer;
                const footerTop = footer?.getBoundingClientRect().top;
                let top = Math.max(0, headerBottom);
                let bottom = host.innerHeight;
                for (const area of scrollAreas) {
                    const bounds = area.getBoundingClientRect();
                    top = Math.max(top, bounds.top);
                    bottom = Math.min(bottom, bounds.bottom);
                }
                if (footerTop > top && footerTop < bottom) bottom = footerTop;
                return {top, bottom};
            }

            doc.querySelectorAll(".chat-more-answer").forEach(button => button.remove());
            const arrow = doc.createElement("button");
            let scrolledUp = false;
            const trackedAreas = new Set([...scrollAreas, doc.scrollingElement]);
            const scrollPositions = new Map(
                [...trackedAreas].map(area => [area, area.scrollTop])
            );
            if (showMore) {
                arrow.type = "button";
                arrow.textContent = "↓ More of this answer";
                arrow.className = "chat-more-answer";
                arrow.hidden = true;
                doc.body.append(arrow);
            }

            function updateArrow() {
                if (!showMore || !frame.isConnected || !arrow.isConnected) return;
                const {top, bottom} = visibleBounds();
                const bounds = answer.getBoundingClientRect();
                const atBottom = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop <= 2;
                arrow.hidden = !scrolledUp || atBottom || bottom <= top
                    || bounds.top >= bottom || bounds.bottom <= bottom + 12;
                arrow.style.top = Math.max(top, bottom - 42) + "px";
                arrow.style.left = (bounds.left + bounds.width / 2) + "px";
            }

            function positionTurn() {
                const {top, bottom} = visibleBounds();
                const available = bottom - top;
                if (available <= 0) return;
                const questionTop = question.getBoundingClientRect().top;
                const height = answer.getBoundingClientRect().bottom - questionTop;
                const inset = Math.max(12, Math.round((available - height) / 2));
                scroller.scrollTop += questionTop - top - inset;
                scrollPositions.set(scroller, scroller.scrollTop);
                updateArrow();
            }

            arrow.addEventListener("click", () => {
                scrolledUp = false;
                arrow.hidden = true;
                const {bottom} = visibleBounds();
                const remaining = answer.getBoundingClientRect().bottom - bottom + 12;
                scroller.scrollTop += Math.max(0, remaining);
                scrollPositions.set(scroller, scroller.scrollTop);
            });

            function onScroll(event) {
                const area = event.target === doc ? doc.scrollingElement : event.target;
                if (!trackedAreas.has(area)) return;
                if (area.scrollTop < scrollPositions.get(area)) scrolledUp = true;
                scrollPositions.set(area, area.scrollTop);
                updateArrow();
            }

            doc.addEventListener("scroll", onScroll, true);
            host.addEventListener("resize", updateArrow);
            const layout = new host.ResizeObserver(updateArrow);
            layout.observe(answer);
            const cleanup = new host.MutationObserver(() => {
                if (frame.isConnected) return;
                arrow.remove();
                doc.removeEventListener("scroll", onScroll, true);
                host.removeEventListener("resize", updateArrow);
                layout.disconnect();
                cleanup.disconnect();
            });
            cleanup.observe(doc.body, {childList: true, subtree: true});
            host.requestAnimationFrame(() => host.requestAnimationFrame(positionTurn));
        }
        </script>
        """.replace("__SHOW_MORE__", "true" if stage == "answer" else "false"),
        height=0,
    )


with chat_history:
    st.title("Campaign Analytics")
    st.markdown(
        '<p class="campaign-intro">Ask questions about your campaign data, compare spend '
        'and conversions across campaigns, and see how performance changes over time. '
        'Use forecasts and recommendations to decide what to investigate next.</p>',
        unsafe_allow_html=True,
    )
    analysis, charts = st.columns(2)
    metrics, trends = st.columns(2)
    tool_buttons = (
        (analysis, "Campaign analyses", "analysis",
         "Analyze performance or get recommendations for one campaign or all campaigns."),
        (charts, "Campaign comparison", "comparison",
         "Compare selected campaigns side by side using a metrics table and bar chart."),
        (metrics, "Metrics Statistics", "metrics",
         "See budget, spend, event counts, conversion rate, and cost metrics for every campaign."),
        (trends, "Time series", "time_series",
         "Explore daily or weekly views, clicks, and conversions, with trends and forecasts when available."),
    )
    tooltip_styles = """
        [data-testid="stMainBlockContainer"] { padding-bottom: 1.5rem; }
        .st-key-comparison_chat_history { overscroll-behavior-y: contain; }
        .chat-more-answer[hidden] { display: none !important; }
        .chat-more-answer {
            position: fixed;
            transform: translateX(-50%);
            z-index: 20;
            padding: .35rem .75rem;
            border: 1px solid #00796b;
            border-radius: 1rem;
            background: #fff;
            color: #00665a;
            font-size: .8rem;
            cursor: pointer;
            box-shadow: 0 2px 8px #0002;
        }

        [class*="st-key-suggested_questions_"] details {
            background: transparent;
            border-color: rgba(127, 127, 127, .28);
        }
        [class*="st-key-suggested_questions_"] summary {
            background: rgba(127, 127, 127, .045);
        }
        [class*="st-key-suggested_questions_"] summary:hover {
            background: rgba(127, 127, 127, .10);
        }

        .campaign-intro {
            max-width: 42rem;
            font-size: 1.0625rem;
            line-height: 1.6;
            margin: 0 0 .75rem;
            opacity: .85;
        }
        [class*="st-key-tool_"] button {
            transition: background-color .18s ease, border-color .18s ease;
        }
        [class*="st-key-tool_"] button:hover {
            background-color: rgba(0, 121, 107, .08);
            border-color: rgba(0, 121, 107, .65);
        }
        @media (prefers-reduced-motion: reduce) {
            [class*="st-key-tool_"] button { transition: none; }
        }
        :is([class*="st-key-tool_"] button, [class*="st-key-suggested_questions_"]) { position: relative; overflow: visible; }
        :is([class*="st-key-tool_"] button, [class*="st-key-suggested_questions_"])::after {
            position: absolute;
            left: 50%;
            transform: translateX(-50%);
            z-index: 5;
            width: max-content;
            max-width: min(15rem, 100%);
            padding: .55rem .7rem;
            border-radius: .4rem;
            background: #25272b;
            color: #fff;
            font-size: .8rem;
            font-weight: 400;
            line-height: 1.4;
            text-align: left;
            white-space: normal;
            pointer-events: none;
            visibility: hidden;
        }
        :is([class*="st-key-tool_"]:has(button:hover, button:focus-visible), [class*="st-key-suggested_questions_"]:has(summary:hover, summary:focus-visible)) {
            position: relative;
            z-index: 5;
        }
        [class*="st-key-tool_"] button::after {
            top: calc(100% + .45rem);
        }
        [class*="st-key-suggested_questions_"]::after {
            top: calc(100% + .45rem);
        }
        [class*="st-key-suggested_questions_"]:has(details[open])::after {
            top: auto;
            bottom: calc(100% + .45rem);
        }
        [class*="st-key-tool_"] button:is(:hover, :focus-visible)::after,
        [class*="st-key-suggested_questions_"]:has(summary:is(:hover, :focus-visible))::after {
            visibility: visible;
            transition: visibility 0s 0.4s;
        }
        :is([class*="st-key-tool_"] button, [class*="st-key-suggested_questions_"]):active::after {
            visibility: hidden;
            transition: none;
        }
    """
    tooltip_content = "".join(
        f".st-key-tool_{key} button::after {{ content: {json.dumps(description)}; }}"
        for _, _, key, description in tool_buttons
    )
    suggested_tooltip = json.dumps("Start with an example question. Click any suggestion to send it to the campaign assistant.")
    tooltip_content += f'[class*="st-key-suggested_questions_"]::after {{ content: {suggested_tooltip}; }}' 
    st.markdown(f"<style>{tooltip_styles}{tooltip_content}</style>", unsafe_allow_html=True)
    selected_tool = {
        "Compare campaigns": "Campaign comparison",
        "Statistics & metrics": "Metrics Statistics",
    }.get(active_tool, active_tool)
    for column, label, key, _ in tool_buttons:
        widget_key = f"tool_{key}"
        if selected_tool == label:
            st.markdown(
                f"<style>.st-key-{widget_key} button {{"
                "background: rgba(0, 121, 107, .15);"
                "border-color: rgba(0, 121, 107, .65);"
                "}</style>",
                unsafe_allow_html=True,
            )
        if column.button(label, key=widget_key, use_container_width=True):
            state.campaign_panel = None if selected_tool == label else label
            st.rerun()

    workflow_prompt = None
    if selected_tool == "Campaign analyses":
        with st.container(border=True):
            workflow_prompt = analysis_prompt()

    starter_prompt = state.pop("pending_starter_prompt", None)
    if workflow_prompt and not conversation.messages:
        state.starter_revision = state.get("starter_revision", 0) + 1
    starter_revision = state.get("starter_revision", 0)
    with st.container(key=f"suggested_questions_{starter_revision}"):
        with st.expander(
            "Not sure what to ask? Pick a suggested question",
            expanded=False,
        ):
            for question in SUGGESTED_QUESTIONS:
                st.button(question, on_click=queue_starter_question, args=(question,))

    reveal_answer = state.pop("reveal_latest_answer", None) == active_id
    for index, (role, content) in enumerate(conversation.messages):
        with st.chat_message(role):
            if reveal_answer and index == len(conversation.messages) - 1:
                reveal_chat_turn("answer")
            st.markdown(content)

follow_up_prompt = None
with composer:
    if conversation.follow_ups:
        st.caption("Continue exploring")
        for index, question in enumerate(conversation.follow_ups):
            if st.button(question, key=f"follow_up_{active_id}_{index}"):
                follow_up_prompt = question
    typed_prompt = st.chat_input(
        "Ask about your campaigns",
        key=f"prompt_{active_id}",
        on_submit=collapse_starters_on_first_message,
    )

prompt = typed_prompt or follow_up_prompt or workflow_prompt or starter_prompt
if prompt:
    if not request_lock.acquire(blocking=False):
        st.info("An answer is already being generated. Please wait for it to finish.")
        st.stop()

    committed = False
    try:
        needs_title = not conversation.messages and not conversation.title
        pending_turn = replace(conversation, messages=conversation.messages.copy())
        pending_turn.add_question(prompt)
        with chat_history:
            with st.chat_message("user"):
                st.markdown(prompt)
            with st.chat_message("assistant"):
                reveal_chat_turn("loading")
                with st.spinner("Analyzing campaigns…"):
                    try:
                        response = state.event_loop.run(
                            asyncio.wait_for(ask_agent(state, pending_turn, prompt), timeout=60)
                        )
                        response, title = split_chat_title(response)
                        if needs_title and title:
                            pending_turn.title = title
                        answer, pending_turn.follow_ups = split_follow_ups(response)
                    except TimeoutError:
                        pending_turn.session_id = None
                        answer = "The request timed out. Please try again."
                    except APIError as exc:
                        pending_turn.session_id = None
                        answer = f"Gemini request failed ({exc.code}). Please try again."
        pending_turn.messages.append(("assistant", answer))
        state.conversations[active_id] = pending_turn
        committed = True
        state.reveal_latest_answer = active_id
        save_chats(state)
    finally:
        # If Streamlit interrupts a run, restore context from committed messages.
        if not committed:
            conversation.session_id = None
        request_lock.release()
    st.rerun()
