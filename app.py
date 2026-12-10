"""Carolits — monitor your body function in one calm dashboard.

Run locally with:

    streamlit run app.py
"""

from __future__ import annotations

import random
import time as time_module
from datetime import date, datetime, time, timedelta
from typing import Any

import pandas as pd
import streamlit as st

import alerts
import db
import fitbit
import location_component
import metrics
import notifications
import pwa
import voice_component
import watch_sync

st.set_page_config(
    page_title="Carolits · Body function monitor",
    page_icon=":material/monitor_heart:",
    layout="wide",
)

pwa.inject()

SEX_OPTIONS = ["Prefer not to say", "Female", "Male", "Other"]

GOAL_FALLBACKS = {
    "goal_calories": 2200.0,
    "goal_water_l": 2.5,
    "goal_sleep_h": 8.0,
    "goal_steps": 8000,
}

CSV_COLUMNS = {
    "day": "Day",
    "weight_kg": "Weight (kg)",
    "calories": "Calories (kcal)",
    "water_l": "Water (L)",
    "sleep_h": "Sleep (h)",
    "steps": "Steps",
    "workout_min": "Workout (min)",
    "resting_hr": "Resting HR (bpm)",
    "notes": "Notes",
}

COLORS = {
    "weight": "#34d399",
    "calories": "#fbbf24",
    "water": "#38bdf8",
    "sleep": "#a78bfa",
    "steps": "#60a5fa",
    "goal": "#fbbf24",
}


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _goal(profile: dict[str, Any], key: str) -> float:
    """Read a goal, falling back to a sensible default."""
    return float(profile.get(key) or GOAL_FALLBACKS[key])


def _load_frame(logs: list[dict[str, Any]]) -> pd.DataFrame:
    """Turn database rows into a date-sorted dataframe."""
    frame = pd.DataFrame(logs, columns=["day", *db.LOG_FIELDS])
    if not frame.empty:
        frame["day"] = pd.to_datetime(frame["day"])
        frame = frame.sort_values("day").reset_index(drop=True)
    # Chart labels are the same for every trend, so format them once here
    # instead of on each chart render.
    frame["day_label"] = frame["day"].dt.strftime("%d %b") if not frame.empty else ""
    return frame


def _latest_weigh_in(logs: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((log for log in logs if log.get("weight_kg")), None)


def _clean_optional(value: Any) -> Any:
    """Turn widget zero/empty sentinels into ``None`` before saving."""
    if value is None:
        return None
    if isinstance(value, (int, float)) and value == 0:
        return None
    return value


def _clear_day_widgets(day_iso: str) -> None:
    for key in list(st.session_state.keys()):
        if key.endswith(f"_{day_iso}"):
            del st.session_state[key]


def _flash(message: str) -> None:
    st.session_state["flash"] = message


def _query_value(key: str) -> str:
    """Read one query string value as a plain string."""
    value = st.query_params.get(key)
    if isinstance(value, list):
        return value[0] if value else ""
    return value or ""


def _handle_fitbit_callback() -> None:
    """Finish a Fitbit OAuth redirect before the page renders."""
    code = _query_value("code")
    error = _query_value("error")
    if error:
        description = _query_value("error_description") or error
        _flash(f"Fitbit connection failed: {description}")
        st.session_state["watch_message"] = {
            "kind": "error",
            "text": f"Fitbit connection failed: {description}",
            "details": [],
        }
        st.query_params.clear()
        st.rerun()
    if not code:
        return
    if st.session_state.get("_fitbit_last_code") == code:
        return

    st.session_state["_fitbit_last_code"] = code
    if not fitbit.verify_state(_query_value("state")):
        message = "The Fitbit connection request expired. Please connect again."
        st.session_state["watch_message"] = {
            "kind": "error",
            "text": message,
            "details": [],
        }
        _flash(message)
    else:
        try:
            fitbit.exchange_code(code)
        except fitbit.FitbitError as exc:
            st.session_state["watch_message"] = {
                "kind": "error",
                "text": str(exc),
                "details": [],
            }
            _flash(f"Fitbit connection failed: {exc}")
        else:
            message = "Fitbit connected. Your next sync is ready."
            st.session_state["watch_message"] = {
                "kind": "success",
                "text": message,
                "details": [],
            }
            _flash(message)

    st.query_params.clear()
    st.rerun()


def _pretty_time(value: str | None) -> str:
    """Format an ISO timestamp for display, falling back to the raw value."""
    if not value:
        return "Never"
    try:
        return datetime.fromisoformat(value).strftime("%d %b %Y, %H:%M")
    except (TypeError, ValueError):
        return str(value)


def _queue_message(
    scope: str,
    kind: str,
    text: str,
    details: list[str] | None = None,
) -> None:
    """Store a message that survives the next rerun."""
    st.session_state[f"{scope}_message"] = {
        "kind": kind,
        "text": text,
        "details": [detail for detail in (details or []) if detail],
    }


def _show_message(scope: str) -> None:
    """Render and clear a message queued for this section."""
    message = st.session_state.pop(f"{scope}_message", None)
    if not message:
        return
    renderer = getattr(st, message["kind"], st.info)
    renderer(message["text"])
    for detail in message["details"]:
        st.caption(detail)


def _queue_sync_result(scope: str, result: Any) -> None:
    if result.error:
        _queue_message(scope, "error", result.error)
    elif result.days_updated:
        _queue_message(scope, "success", result.summary, result.warnings)
    else:
        _queue_message(scope, "info", result.summary, result.warnings)


def _deadline_time(value: Any) -> time:
    """Turn a stored HH:MM value into a time widget value."""
    try:
        hour, minute = str(value or "21:00").split(":", 1)
        return time(int(hour), int(minute))
    except (TypeError, ValueError):
        return time(21, 0)


def _seed_demo_data() -> None:
    """Load two weeks of plausible readings so the dashboard is not empty."""
    rng = random.Random(7)
    start = date.today() - timedelta(days=13)
    weight = 74.6

    for offset in range(14):
        day = start + timedelta(days=offset)
        weight -= rng.uniform(-0.12, 0.26)
        db.upsert_log(
            day.isoformat(),
            {
                "weight_kg": round(weight, 1),
                "calories": round(rng.uniform(1750, 2550)),
                "water_l": round(rng.uniform(1.6, 3.2), 1),
                "sleep_h": round(rng.uniform(6.2, 8.4), 1),
                "steps": int(rng.uniform(4200, 12500)),
                "workout_min": rng.choice([0, 0, 20, 30, 45]),
                "resting_hr": rng.randint(58, 72),
                "notes": "",
            },
        )


def _goal_text(value: float, goal: float, unit: str, decimals: int) -> str:
    if unit == "steps":
        return f"{value:,.0f} / {goal:,.0f} steps"
    return f"{value:,.{decimals}f} / {goal:,.{decimals}f} {unit}"


def _remaining_text(value: float, goal: float, unit: str, decimals: int) -> str:
    remaining = goal - value
    if unit == "steps":
        if remaining > 0:
            return f"{remaining:,.0f} steps to go"
        return f"Goal met · {abs(remaining):,.0f} steps over"
    if remaining > 0:
        return f"{remaining:,.{decimals}f} {unit} to go"
    return f"Goal met · {abs(remaining):,.{decimals}f} {unit} over"


def _trend_source(frame: pd.DataFrame, column: str, limit: int) -> pd.DataFrame:
    return frame.dropna(subset=[column]).tail(limit)[["day_label", column]]


def _chart_spec(
    source: pd.DataFrame,
    y: str,
    *,
    kind: str,
    color: str,
    name: str,
    number_format: str,
    area: bool = False,
    goal: float | None = None,
    goal_label: str | None = None,
) -> dict[str, Any]:
    """Build a compact ECharts option object for one metric."""
    series: dict[str, Any] = {
        "name": name,
        "type": kind,
        "encode": {"x": "day_label", "y": y},
    }

    if kind == "line":
        series.update(
            {
                "smooth": True,
                "symbol": "circle",
                "symbolSize": 6,
                "lineStyle": {"color": color, "width": 3},
                "itemStyle": {"color": color},
            }
        )
        if area:
            series["areaStyle"] = {"color": color, "opacity": 0.14}
    else:
        series.update(
            {
                "barMaxWidth": 26,
                "itemStyle": {"color": color, "borderRadius": [6, 6, 0, 0]},
            }
        )

    if goal:
        series["markLine"] = {
            "silent": True,
            "symbol": "none",
            "lineStyle": {"color": COLORS["goal"], "type": "dashed", "width": 1.5},
            "label": {
                "color": COLORS["goal"],
                "fontSize": 11,
                "formatter": goal_label or f"Goal {goal:g}",
                "position": "insideEndTop",
            },
            "data": [{"yAxis": goal}],
        }

    y_axis: dict[str, Any] = {"type": "value", "splitNumber": 4}
    if kind == "line":
        y_axis["scale"] = True
        values = [float(value) for value in source[y].dropna()]
        if goal is not None:
            values.append(float(goal))
        if values:
            low, high = min(values), max(values)
            pad = max((high - low) * 0.18, 0.5 if high < 20 else 1.0)
            y_axis["min"] = round(low - pad, 1)
            y_axis["max"] = round(high + pad, 1)

    return {
        "dataset": {"source": source},
        "tooltip": {"trigger": "axis", "valueFormatter": number_format},
        "grid": {"left": 8, "right": 20, "top": 34, "bottom": 8, "containLabel": True},
        "xAxis": {
            "type": "category",
            "boundaryGap": kind == "bar",
            "axisTick": {"show": False},
            "axisLabel": {"hideOverlap": True},
        },
        "yAxis": y_axis,
        "series": [series],
    }


def _chart(
    title: str,
    icon: str,
    source: pd.DataFrame,
    y: str,
    *,
    kind: str,
    color: str,
    name: str,
    number_format: str,
    alt: str,
    area: bool = False,
    goal: float | None = None,
    goal_label: str | None = None,
    height: int = 280,
) -> None:
    st.subheader(title, icon=icon)
    if source.empty:
        st.caption("Nothing logged yet.")
        return
    st.echarts_chart(
        _chart_spec(
            source,
            y,
            kind=kind,
            color=color,
            name=name,
            number_format=number_format,
            area=area,
            goal=goal,
            goal_label=goal_label,
        ),
        height=height,
        alt=alt,
    )


def _goal_card(
    column: Any,
    *,
    label: str,
    icon: str,
    value: float | None,
    goal: float,
    unit: str,
    decimals: int,
) -> None:
    with column:
        st.markdown(f":material/{icon}: **{label}**")
        if value is None:
            st.progress(0.0, text=_goal_text(0.0, goal, unit, decimals))
            st.caption("Not logged today")
            return

        ratio = max(0.0, min(float(value) / goal, 1.0)) if goal else 0.0
        st.progress(ratio, text=_goal_text(float(value), goal, unit, decimals))
        st.caption(_remaining_text(float(value), goal, unit, decimals))


def _delta(current: float | None, previous: float | None, unit: str, decimals: int = 1) -> str | None:
    if current is None or previous is None:
        return None
    change = current - previous
    if abs(change) < (10 ** -decimals) / 2:
        change = 0.0
    if unit == "steps":
        return f"{change:+,.0f} steps vs last week"
    if unit == "kcal":
        return f"{change:+,.0f} kcal vs last week"
    return f"{change:+.{decimals}f} {unit} vs last week"


# --------------------------------------------------------------------------- #
# Dashboard
# --------------------------------------------------------------------------- #
def _render_dashboard(
    logs: list[dict[str, Any]],
    frame: pd.DataFrame,
    profile: dict[str, Any],
    today: date,
) -> None:
    latest = _latest_weigh_in(logs)
    latest_weight = latest["weight_kg"] if latest else None
    previous_weight = (
        next(
            (log["weight_kg"] for log in logs if log is not latest and log.get("weight_kg")),
            None,
        )
        if latest
        else None
    )
    bmi_value = metrics.bmi(latest_weight, profile.get("height_cm"))

    calorie_goal = _goal(profile, "goal_calories")
    water_goal = _goal(profile, "goal_water_l")
    sleep_goal = _goal(profile, "goal_sleep_h")
    steps_goal = _goal(profile, "goal_steps")

    today_iso = today.isoformat()
    today_log = next((log for log in logs if log["day"] == today_iso), {})
    streak = metrics.streak([log["day"] for log in logs], today)

    # Headline metrics ------------------------------------------------------ #
    with st.grid(4):
        if latest:
            weight_delta = (
                f"{latest_weight - previous_weight:+.1f} kg vs previous"
                if previous_weight
                else None
            )
            st.metric(
                "Weight (latest)",
                f"{latest_weight:.1f} kg",
                delta=weight_delta,
                delta_color="off",
                border=True,
                height="stretch",
                help=f"Logged on {date.fromisoformat(latest['day']):%d %b %Y}",
            )
        else:
            st.metric(
                "Weight (latest)",
                "—",
                border=True,
                height="stretch",
                help="No weight logged yet",
            )

        st.metric(
            "BMI",
            f"{bmi_value:.1f}" if bmi_value else "—",
            border=True,
            height="stretch",
            help=(
                metrics.bmi_category(bmi_value)
                if bmi_value
                else "Add your height in Settings to calculate BMI"
            ),
        )

        calories_today = today_log.get("calories")
        if calories_today:
            remaining = calorie_goal - calories_today
            delta = (
                f"{remaining:,.0f} kcal left"
                if remaining >= 0
                else f"{abs(remaining):,.0f} kcal over"
            )
            st.metric(
                "Calories today",
                f"{calories_today:,.0f} kcal",
                delta=delta,
                delta_color="off",
                border=True,
                height="stretch",
            )
        else:
            st.metric(
                "Calories today",
                "—",
                border=True,
                height="stretch",
                help="Nothing logged yet today",
            )

        st.metric(
            "Logging streak",
            f"{streak} day{'s' if streak != 1 else ''}",
            border=True,
            height="stretch",
            help="Consecutive days with at least one entry",
        )

    # Today's goals --------------------------------------------------------- #
    st.subheader("Today's goals", icon=":material/target:")
    goal_columns = st.columns(4, border=True)
    _goal_card(
        goal_columns[0],
        label="Calories",
        icon="restaurant",
        value=today_log.get("calories"),
        goal=calorie_goal,
        unit="kcal",
        decimals=0,
    )
    _goal_card(
        goal_columns[1],
        label="Water",
        icon="water_drop",
        value=today_log.get("water_l"),
        goal=water_goal,
        unit="L",
        decimals=1,
    )
    _goal_card(
        goal_columns[2],
        label="Sleep",
        icon="bedtime",
        value=today_log.get("sleep_h"),
        goal=sleep_goal,
        unit="h",
        decimals=1,
    )
    _goal_card(
        goal_columns[3],
        label="Steps",
        icon="directions_walk",
        value=today_log.get("steps"),
        goal=steps_goal,
        unit="steps",
        decimals=0,
    )

    # Weekly summary -------------------------------------------------------- #
    week = frame[frame["day"].dt.date >= today - timedelta(days=6)]
    previous_week = frame[
        (frame["day"].dt.date >= today - timedelta(days=13))
        & (frame["day"].dt.date <= today - timedelta(days=7))
    ]

    week_weight = metrics.average(week["weight_kg"].tolist())
    week_calories = metrics.average(week["calories"].tolist())
    week_sleep = metrics.average(week["sleep_h"].tolist())
    week_steps = metrics.average(week["steps"].tolist())

    st.subheader("This week at a glance", icon=":material/insights:")
    with st.grid(4):
        st.metric(
            "Average weight",
            f"{week_weight:.1f} kg" if week_weight else "—",
            delta=_delta(week_weight, metrics.average(previous_week["weight_kg"].tolist()), "kg"),
            delta_color="off",
            border=True,
            height="stretch",
        )
        st.metric(
            "Average calories",
            f"{week_calories:,.0f} kcal" if week_calories else "—",
            delta=_delta(week_calories, metrics.average(previous_week["calories"].tolist()), "kcal"),
            delta_color="off",
            border=True,
            height="stretch",
        )
        st.metric(
            "Average sleep",
            f"{week_sleep:.1f} h" if week_sleep else "—",
            delta=_delta(week_sleep, metrics.average(previous_week["sleep_h"].tolist()), "h"),
            delta_color="off",
            border=True,
            height="stretch",
        )
        st.metric(
            "Average steps",
            f"{week_steps:,.0f}" if week_steps else "—",
            delta=_delta(week_steps, metrics.average(previous_week["steps"].tolist()), "steps"),
            delta_color="off",
            border=True,
            height="stretch",
        )

    workout_total = int(week["workout_min"].fillna(0).sum())
    resting_hr = metrics.average(week["resting_hr"].tolist())
    summary = f"Logged {len(week)} of the last 7 days"
    if workout_total:
        summary += f" · {workout_total:,} workout minutes"
    if resting_hr is not None:
        summary += f" · resting heart rate {resting_hr:.0f} bpm"
    st.caption(summary)

    # Trends ---------------------------------------------------------------- #
    st.subheader("Trends", icon=":material/trending_up:")

    weight_data = _trend_source(frame, "weight_kg", 30)
    calorie_data = _trend_source(frame, "calories", 14)
    steps_data = _trend_source(frame, "steps", 14)
    water_data = _trend_source(frame, "water_l", 14)
    sleep_data = _trend_source(frame, "sleep_h", 14)

    left, right = st.columns(2, border=True)
    with left:
        _chart(
            "Weight",
            ":material/monitor_weight:",
            weight_data,
            "weight_kg",
            kind="line",
            color=COLORS["weight"],
            name="Weight",
            number_format="%.1f kg",
            area=True,
            goal=profile.get("goal_weight_kg"),
            goal_label=(
                f"Goal {profile['goal_weight_kg']:g} kg" if profile.get("goal_weight_kg") else None
            ),
            alt=(
                f"Line chart of weight in kilograms over the last {len(weight_data)} logged days."
                if not weight_data.empty
                else "Weight trend chart."
            ),
        )
    with right:
        _chart(
            "Calories",
            ":material/local_fire_department:",
            calorie_data,
            "calories",
            kind="bar",
            color=COLORS["calories"],
            name="Calories",
            number_format="%,.0f kcal",
            goal=calorie_goal,
            goal_label=f"Goal {calorie_goal:,.0f} kcal",
            alt=(
                f"Bar chart of daily calories over the last {len(calorie_data)} logged days, "
                f"with a dashed goal line at {calorie_goal:,.0f} kcal."
                if not calorie_data.empty
                else "Calorie trend chart."
            ),
        )

    left, right = st.columns(2, border=True)
    with left:
        _chart(
            "Steps",
            ":material/directions_walk:",
            steps_data,
            "steps",
            kind="bar",
            color=COLORS["steps"],
            name="Steps",
            number_format="%,.0f steps",
            goal=steps_goal,
            goal_label=f"Goal {steps_goal:,.0f}",
            alt=(
                f"Bar chart of daily steps over the last {len(steps_data)} logged days, "
                f"with a dashed goal line at {steps_goal:,.0f} steps."
                if not steps_data.empty
                else "Steps trend chart."
            ),
        )
    with right:
        _chart(
            "Water",
            ":material/water_drop:",
            water_data,
            "water_l",
            kind="line",
            color=COLORS["water"],
            name="Water",
            number_format="%.1f L",
            area=True,
            goal=water_goal,
            goal_label=f"Goal {water_goal:g} L",
            alt=(
                f"Line chart of daily water in litres over the last {len(water_data)} logged days, "
                f"with a dashed goal line at {water_goal:g} litres."
                if not water_data.empty
                else "Water trend chart."
            ),
        )

    with st.container(border=True):
        _chart(
            "Sleep",
            ":material/bedtime:",
            sleep_data,
            "sleep_h",
            kind="bar",
            color=COLORS["sleep"],
            name="Sleep",
            number_format="%.1f h",
            goal=sleep_goal,
            goal_label=f"Goal {sleep_goal:g} h",
            alt=(
                f"Bar chart of nightly sleep in hours over the last {len(sleep_data)} logged days, "
                f"with a dashed goal line at {sleep_goal:g} hours."
                if not sleep_data.empty
                else "Sleep trend chart."
            ),
        )


# --------------------------------------------------------------------------- #
# Log a day
# --------------------------------------------------------------------------- #
def _render_log_form(today: date) -> None:
    st.subheader("Log or update a day", icon=":material/edit_note:")
    st.caption(
        "Pick a day, fill in what you tracked, and save. Leave a field empty if "
        "you did not record it. Saving an existing day updates it."
    )

    chosen = st.date_input(
        "Day",
        value=today,
        max_value=today,
        key="log_day",
        help="You can backfill earlier days.",
    )
    chosen_iso = chosen.isoformat()
    existing = db.get_log(chosen_iso) or {}

    with st.form("log_form", border=True):
        c1, c2, c3 = st.columns(3)
        weight = c1.number_input(
            "Weight (kg)",
            min_value=20.0,
            max_value=400.0,
            value=existing.get("weight_kg"),
            step=0.1,
            format="%.1f",
            placeholder="e.g. 72.4",
            key=f"weight_{chosen_iso}",
        )
        calories = c2.number_input(
            "Calories eaten (kcal)",
            min_value=0.0,
            max_value=20000.0,
            value=existing.get("calories"),
            step=50.0,
            format="%.0f",
            placeholder="e.g. 2100",
            key=f"calories_{chosen_iso}",
        )
        water = c3.number_input(
            "Water (L)",
            min_value=0.0,
            max_value=20.0,
            value=existing.get("water_l"),
            step=0.1,
            format="%.1f",
            placeholder="e.g. 2.5",
            key=f"water_{chosen_iso}",
        )

        c4, c5, c6 = st.columns(3)
        sleep = c4.number_input(
            "Sleep (hours)",
            min_value=0.0,
            max_value=24.0,
            value=existing.get("sleep_h"),
            step=0.25,
            format="%.2f",
            placeholder="e.g. 7.5",
            key=f"sleep_{chosen_iso}",
        )
        steps = c5.number_input(
            "Steps",
            min_value=0,
            max_value=200000,
            value=existing.get("steps"),
            step=500,
            placeholder="e.g. 8500",
            key=f"steps_{chosen_iso}",
        )
        workout = c6.number_input(
            "Workout (minutes)",
            min_value=0,
            max_value=1440,
            value=existing.get("workout_min"),
            step=5,
            placeholder="e.g. 30",
            key=f"workout_{chosen_iso}",
        )

        c7, c8 = st.columns([1, 2])
        resting_hr = c7.number_input(
            "Resting heart rate (bpm)",
            min_value=0,
            max_value=250,
            value=existing.get("resting_hr"),
            step=1,
            placeholder="e.g. 62",
            key=f"hr_{chosen_iso}",
        )
        notes = c8.text_area(
            "Notes",
            value=existing.get("notes") or "",
            placeholder="How did the body feel today?",
            height=86,
            key=f"notes_{chosen_iso}",
        )

        submitted = st.form_submit_button(
            f"Save {chosen:%d %b %Y}",
            type="primary",
            icon=":material/save:",
            width="stretch",
            key="save_log",
        )

    if submitted:
        db.upsert_log(
            chosen_iso,
            {
                "weight_kg": _clean_optional(weight),
                "calories": _clean_optional(calories),
                "water_l": _clean_optional(water),
                "sleep_h": _clean_optional(sleep),
                "steps": int(steps) if steps else None,
                "workout_min": int(workout) if workout else None,
                "resting_hr": int(resting_hr) if resting_hr else None,
                "notes": notes.strip(),
            },
        )
        _flash(f"Saved {chosen:%d %b %Y}.")
        st.rerun()


# --------------------------------------------------------------------------- #
# History
# --------------------------------------------------------------------------- #
def _render_history(logs: list[dict[str, Any]], frame: pd.DataFrame, today: date) -> None:
    st.subheader("History", icon=":material/history:")

    if frame.empty:
        st.info(
            "No entries yet. Use the Log a day tab to add your first one.",
            icon=":material/edit_note:",
        )
        return

    display = frame.sort_values("day", ascending=False).copy()
    display["day"] = display["day"].dt.strftime("%d %b %Y")
    display = display.rename(columns=CSV_COLUMNS)
    display = display[[*CSV_COLUMNS.values()]]

    st.dataframe(
        display,
        hide_index=True,
        width="stretch",
        height=420,
        alt=(
            "Table of logged days, newest first, showing weight, calories, water, "
            "sleep, steps, workouts, resting heart rate and notes."
        ),
        column_config={
            "Weight (kg)": st.column_config.NumberColumn(format="%.1f"),
            "Calories (kcal)": st.column_config.NumberColumn(format="%,.0f"),
            "Water (L)": st.column_config.NumberColumn(format="%.1f"),
            "Sleep (h)": st.column_config.NumberColumn(format="%.2f"),
            "Steps": st.column_config.NumberColumn(format="%d"),
            "Workout (min)": st.column_config.NumberColumn(format="%d"),
            "Resting HR (bpm)": st.column_config.NumberColumn(format="%d"),
        },
    )

    csv_ready = frame.sort_values("day", ascending=False).copy()
    csv_ready["day"] = csv_ready["day"].dt.strftime("%Y-%m-%d")
    csv_ready = csv_ready[[*CSV_COLUMNS]]
    st.download_button(
        "Download CSV",
        data=csv_ready.rename(columns=CSV_COLUMNS).to_csv(index=False).encode("utf-8"),
        file_name=f"carolits-{today.isoformat()}.csv",
        mime="text/csv",
        icon=":material/download:",
    )

    st.subheader("Delete an entry", icon=":material/delete:")
    day_options = [log["day"] for log in logs]
    to_delete = st.selectbox(
        "Day",
        options=day_options,
        format_func=lambda value: date.fromisoformat(value).strftime("%d %b %Y"),
        key="delete_day",
    )
    confirm = st.checkbox("Yes, permanently delete this entry", key="confirm_delete")
    if st.button(
        "Delete entry",
        icon=":material/delete:",
        disabled=not confirm,
        key="delete_entry",
    ):
        db.delete_log(to_delete)
        _clear_day_widgets(to_delete)
        st.session_state.pop("delete_day", None)
        st.session_state.pop("confirm_delete", None)
        _flash(f"Deleted {date.fromisoformat(to_delete):%d %b %Y}.")
        st.rerun()


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
def _render_settings(profile: dict[str, Any]) -> None:
    st.subheader("Profile and goals", icon=":material/settings:")
    st.caption(
        "Height unlocks BMI. Goals drive the progress bars and the dashed lines "
        "on your charts."
    )

    sex_index = SEX_OPTIONS.index(profile["sex"]) if profile["sex"] in SEX_OPTIONS else 0

    with st.form("profile_form", border=True):
        st.markdown("**Profile**")
        s1, s2, s3 = st.columns(3)
        name = s1.text_input(
            "Name",
            value=profile.get("name") or "",
            key="profile_name",
        )
        sex = s2.selectbox(
            "Sex",
            SEX_OPTIONS,
            index=sex_index,
            key="profile_sex",
        )
        age = s3.number_input(
            "Age",
            min_value=0,
            max_value=120,
            value=int(profile["age"]) if profile.get("age") else 0,
            step=1,
            key="profile_age",
        )

        s4, s5 = st.columns(2)
        height = s4.number_input(
            "Height (cm)",
            min_value=0.0,
            max_value=250.0,
            value=float(profile["height_cm"]) if profile.get("height_cm") else 0.0,
            step=0.5,
            format="%.1f",
            help="Used only to calculate BMI.",
            key="profile_height",
        )
        goal_weight = s5.number_input(
            "Goal weight (kg)",
            min_value=20.0,
            max_value=400.0,
            value=float(profile["goal_weight_kg"]) if profile.get("goal_weight_kg") else None,
            step=0.5,
            format="%.1f",
            placeholder="e.g. 70.0",
            help="Shows a dashed goal line on the weight chart.",
            key="profile_goal_weight",
        )

        st.markdown("**Daily goals**")
        s6, s7, s8, s9 = st.columns(4)
        goal_calories = s6.number_input(
            "Calories (kcal)",
            min_value=0.0,
            max_value=20000.0,
            value=float(_goal(profile, "goal_calories")),
            step=50.0,
            format="%.0f",
            key="profile_goal_calories",
        )
        goal_water = s7.number_input(
            "Water (L)",
            min_value=0.0,
            max_value=20.0,
            value=float(_goal(profile, "goal_water_l")),
            step=0.1,
            format="%.1f",
            key="profile_goal_water",
        )
        goal_sleep = s8.number_input(
            "Sleep (h)",
            min_value=0.0,
            max_value=24.0,
            value=float(_goal(profile, "goal_sleep_h")),
            step=0.25,
            format="%.2f",
            key="profile_goal_sleep",
        )
        goal_steps = s9.number_input(
            "Steps",
            min_value=0,
            max_value=200000,
            value=int(_goal(profile, "goal_steps")),
            step=500,
            key="profile_goal_steps",
        )

        saved = st.form_submit_button(
            "Save profile and goals",
            type="primary",
            icon=":material/save:",
            width="stretch",
            key="save_profile",
        )

    if saved:
        db.save_profile(
            {
                "name": name.strip(),
                "sex": sex,
                "age": int(age) if age else None,
                "height_cm": float(height) if height else None,
                "goal_weight_kg": float(goal_weight) if goal_weight else None,
                "goal_calories": (
                    float(goal_calories) if goal_calories else GOAL_FALLBACKS["goal_calories"]
                ),
                "goal_water_l": (
                    float(goal_water) if goal_water else GOAL_FALLBACKS["goal_water_l"]
                ),
                "goal_sleep_h": (
                    float(goal_sleep) if goal_sleep else GOAL_FALLBACKS["goal_sleep_h"]
                ),
                "goal_steps": int(goal_steps) if goal_steps else GOAL_FALLBACKS["goal_steps"],
            }
        )
        _flash("Profile and goals saved.")
        st.rerun()

    with st.expander("Where is my data stored?", icon=":material/database:"):
        st.write(
            "Carolits keeps everything in a local SQLite file named `carolits.db` "
            "next to the app. Watch connection tokens are stored in the same local "
            "database. Download a CSV from the History tab whenever you want a backup."
        )
        st.caption(f"Database path: `{db.db_path()}`")

    _render_install_help()


# --------------------------------------------------------------------------- #
# Watch and health data
# --------------------------------------------------------------------------- #
def _render_watch_sync(today: date) -> None:
    _show_message("watch")
    st.subheader("Watch and health data", icon=":material/watch:")
    st.caption(
        "Connect a watch or import an export. Imported readings only fill fields "
        "that are still empty, so they never overwrite something you typed yourself."
    )

    fitbit_device = db.get_device("fitbit")
    fitbit_connected = bool(fitbit_device and fitbit_device.get("access_token"))
    demo_device = db.get_device("demo")

    cards = st.columns(3, border=True)

    with cards[0]:
        st.markdown("**:material/watch: Fitbit**")
        if fitbit_connected:
            assert fitbit_device is not None
            st.badge("Connected", color="green")
            st.caption(f"Last sync: {_pretty_time(fitbit_device.get('last_sync_at'))}")
            if fitbit_device.get("last_error"):
                st.caption(f"Last error: {fitbit_device['last_error']}")
            if st.button(
                "Sync Fitbit now",
                key="fitbit_sync",
                type="primary",
                icon=":material/sync:",
                width="stretch",
            ):
                with st.spinner("Reading the last 7 days from Fitbit…"):
                    result = fitbit.sync(7)
                _queue_sync_result("watch", result)
                st.rerun()
            if st.button(
                "Disconnect Fitbit",
                key="fitbit_disconnect",
                icon=":material/link_off:",
                width="stretch",
            ):
                db.delete_device("fitbit")
                _queue_message("watch", "info", "Fitbit disconnected on this device.")
                st.rerun()
        elif fitbit.is_configured():
            st.badge("Ready to connect", color="blue")
            st.link_button(
                "Connect Fitbit",
                fitbit.authorize_url(fitbit.new_state()),
                icon=":material/link:",
                type="primary",
                width="stretch",
            )
            st.caption(f"Redirect URI: `{fitbit.redirect_uri()}`")
            st.caption(
                "Fitbit sends steps, sleep, resting heart rate, weight and active minutes."
            )
        else:
            st.badge("Setup needed", color="orange")
            st.caption("Add a Fitbit developer app to enable cloud sync.")
            st.code(
                "CAROLITS_FITBIT_CLIENT_ID=...\n"
                "CAROLITS_FITBIT_CLIENT_SECRET=...\n"
                "CAROLITS_BASE_URL=https://your-carolits-host",
                language="bash",
            )
            st.caption(
                "Register `{base}/` as the redirect URI in the Fitbit developer console."
            )

    with cards[1]:
        st.markdown("**:material/favorite: Apple Health**")
        st.badge("File import", color="blue")
        st.caption(
            "Export your health data from the iPhone Health app, then upload "
            "`export.zip` or `export.xml` with the importer below."
        )
        st.caption(
            "A browser app cannot read HealthKit directly. Apple's export is the "
            "private, no-account route."
        )

    with cards[2]:
        st.markdown("**:material/auto_awesome: Demo watch**")
        if demo_device:
            st.badge("Connected", color="green")
            st.caption(f"Last sync: {_pretty_time(demo_device.get('last_sync_at'))}")
        else:
            st.badge("Available", color="blue")
        st.caption(
            "Generate a week of plausible readings to explore trends without a watch."
        )
        if st.button(
            "Sync demo watch",
            key="demo_sync",
            icon=":material/auto_awesome:",
            width="stretch",
        ):
            result = watch_sync.sync_demo(7, today=today)
            _queue_sync_result("watch", result)
            st.rerun()

    st.divider()
    st.subheader("Import an export", icon=":material/upload_file:")
    st.caption(
        "Accepts Apple Health ZIP/XML, or a CSV/JSON table with a date column and "
        "any of: steps, sleep_h, sleep_minutes, resting_hr, workout_min, weight_kg, "
        "or weight_lb. Garmin, Samsung, Withings and most exporters can produce this."
    )
    uploaded = st.file_uploader(
        "Choose a watch export",
        type=["zip", "xml", "csv", "json"],
        key="watch_file",
        help="Files are read in memory and the parsed daily readings are stored locally.",
    )
    if uploaded is not None:
        st.caption(f"Selected `{uploaded.name}` · {uploaded.size / 1024:,.1f} KB")
        if st.button(
            "Import selected file",
            key="watch_import",
            type="primary",
            icon=":material/upload:",
        ):
            result = watch_sync.import_file(uploaded.getvalue(), uploaded.name)
            _queue_sync_result("watch", result)
            st.rerun()

    st.divider()
    left, right = st.columns(2)
    with left:
        st.subheader("Recent syncs", icon=":material/history:")
        syncs = db.list_syncs(limit=12)
        if syncs:
            sync_frame = pd.DataFrame(
                [
                    {
                        "When": _pretty_time(row["synced_at"]),
                        "Source": row["provider"],
                        "Days updated": row["days_updated"],
                        "Detail": row["detail"] or "",
                    }
                    for row in syncs
                ]
            )
            st.dataframe(sync_frame, hide_index=True, width="stretch")
        else:
            st.caption("No syncs or imports yet.")

    with right:
        st.subheader("Connected devices", icon=":material/devices:")
        devices = db.list_devices()
        if devices:
            device_frame = pd.DataFrame(
                [
                    {
                        "Device": row.get("display_name") or row["provider"].title(),
                        "Status": row.get("status") or "unknown",
                        "Last sync": _pretty_time(row.get("last_sync_at")),
                        "Note": row.get("last_error") or "",
                    }
                    for row in devices
                ]
            )
            st.dataframe(device_frame, hide_index=True, width="stretch")
        else:
            st.caption("No watch connected yet.")


# --------------------------------------------------------------------------- #
# Emergency contacts and alerts
# --------------------------------------------------------------------------- #
def _contact_options(contacts: list[dict[str, Any]]) -> tuple[list[str], dict[str, int]]:
    options = ["Add a new contact"]
    mapping: dict[str, int] = {}
    for contact in contacts:
        label = f"{contact['name']} · priority {contact['priority']} · #{contact['id']}"
        options.append(label)
        mapping[label] = int(contact["id"])
    return options, mapping


def _clear_contact_widgets(suffix: Any) -> None:
    keys = (
        f"contact_name_{suffix}",
        f"contact_relationship_{suffix}",
        f"contact_phone_{suffix}",
        f"contact_email_{suffix}",
        f"contact_priority_{suffix}",
        f"contact_sms_{suffix}",
        f"contact_email_notify_{suffix}",
        f"contact_active_{suffix}",
    )
    for key in keys:
        st.session_state.pop(key, None)
    st.session_state.pop("contact_choice", None)
    st.session_state.pop("contact_delete_confirm", None)


def _render_contacts() -> None:
    st.subheader("Emergency contacts", icon=":material/contacts:")
    st.caption(
        "Every active contact is messaged on every enabled channel. Order them by "
        "priority so your first call is clear in the message history."
    )

    contacts = db.list_contacts()
    if contacts:
        contact_frame = pd.DataFrame(
            [
                {
                    "Priority": row["priority"],
                    "Name": row["name"],
                    "Relationship": row.get("relationship") or "",
                    "Phone": row.get("phone") or "",
                    "Email": row.get("email") or "",
                    "SMS": "yes" if row.get("notify_sms") else "no",
                    "Email alerts": "yes" if row.get("notify_email") else "no",
                    "Active": "yes" if row.get("active") else "no",
                }
                for row in contacts
            ]
        )
        st.dataframe(contact_frame, hide_index=True, width="stretch")
    else:
        st.info(
            "No emergency contacts yet. Add at least one person before relying on "
            "SOS or automatic alerts.",
            icon=":material/person_add:",
        )

    options, mapping = _contact_options(contacts)
    choice = st.selectbox(
        "Add or edit a contact",
        options,
        key="contact_choice",
        help="Pick an existing contact to edit their details, or add someone new.",
    )
    selected = db.get_contact(mapping[choice]) if choice in mapping else None
    suffix = selected["id"] if selected else "new"

    with st.form("contact_form", border=True):
        c1, c2 = st.columns(2)
        name = c1.text_input(
            "Name",
            value=selected["name"] if selected else "",
            key=f"contact_name_{suffix}",
        )
        relationship = c2.text_input(
            "Relationship",
            value=(selected.get("relationship") or "") if selected else "",
            placeholder="e.g. Sister, neighbour, GP",
            key=f"contact_relationship_{suffix}",
        )
        c3, c4 = st.columns(2)
        phone = c3.text_input(
            "Mobile number",
            value=(selected.get("phone") or "") if selected else "",
            placeholder="+254 700 000 000",
            help="Include the country code for SMS.",
            key=f"contact_phone_{suffix}",
        )
        email = c4.text_input(
            "Email address",
            value=(selected.get("email") or "") if selected else "",
            placeholder="name@example.com",
            key=f"contact_email_{suffix}",
        )
        c5, c6 = st.columns([1, 2])
        priority = c5.number_input(
            "Priority",
            min_value=1,
            max_value=99,
            value=int(selected["priority"]) if selected else 1,
            step=1,
            help="1 is contacted first in the message ordering.",
            key=f"contact_priority_{suffix}",
        )
        with c6:
            st.caption("Channels")
            channel_columns = st.columns(3)
            notify_sms = channel_columns[0].checkbox(
                "SMS",
                value=bool(selected.get("notify_sms", True)) if selected else True,
                key=f"contact_sms_{suffix}",
            )
            notify_email = channel_columns[1].checkbox(
                "Email",
                value=bool(selected.get("notify_email", True)) if selected else True,
                key=f"contact_email_notify_{suffix}",
            )
            active = channel_columns[2].checkbox(
                "Active",
                value=bool(selected.get("active", True)) if selected else True,
                key=f"contact_active_{suffix}",
            )

        submitted = st.form_submit_button(
            "Save contact",
            type="primary",
            icon=":material/save:",
            width="stretch",
            key="save_contact",
        )

    if submitted:
        try:
            db.save_contact(
                {
                    "id": selected["id"] if selected else None,
                    "name": name,
                    "relationship": relationship,
                    "phone": phone,
                    "email": email,
                    "priority": priority,
                    "notify_sms": notify_sms,
                    "notify_email": notify_email,
                    "active": active,
                }
            )
        except ValueError as exc:
            st.error(str(exc))
        else:
            _queue_message(
                "emergency",
                "success",
                "Emergency contact saved.",
            )
            _clear_contact_widgets(suffix)
            st.rerun()

    if selected:
        st.divider()
        delete_confirm = st.checkbox(
            f"Yes, delete {selected['name']} from my emergency contacts",
            key="contact_delete_confirm",
        )
        if st.button(
            "Delete contact",
            key="delete_contact",
            icon=":material/delete:",
            disabled=not delete_confirm,
        ):
            db.delete_contact(int(selected["id"]))
            _queue_message("emergency", "info", "Emergency contact deleted.")
            _clear_contact_widgets(suffix)
            st.rerun()


def _render_alert_settings(profile: dict[str, Any], logs: list[dict[str, Any]]) -> None:
    with st.expander("Alert rules and thresholds", icon=":material/tune:"):
        st.caption(
            "Automatic checks only run when monitoring is on. The worker process "
            "or the manual check button below evaluates the same rules."
        )
        with st.form("alert_settings_form", border=True):
            monitor_enabled = st.toggle(
                "Enable automated safety checks",
                value=bool(profile.get("monitor_enabled")),
                help="Required for missed check-in and out-of-range vitals alerts.",
                key="alert_monitor_enabled",
            )
            checkin_enabled = st.toggle(
                "Require a daily check-in",
                value=bool(profile.get("checkin_enabled")),
                key="alert_checkin_enabled",
            )
            c1, c2 = st.columns(2)
            deadline = c1.time_input(
                "Check-in deadline",
                value=_deadline_time(profile.get("checkin_deadline")),
                key="alert_deadline",
            )
            cooldown = c2.number_input(
                "Repeat-alert cooldown (hours)",
                min_value=0,
                max_value=168,
                value=int(profile.get("alert_cooldown_hours") or 0),
                step=1,
                help="0 means no cool-down; deduplication still prevents the same daily alert twice.",
                key="alert_cooldown",
            )

            notify_vitals = st.toggle(
                "Alert on out-of-range resting heart rate or sleep",
                value=bool(profile.get("notify_vitals")),
                key="alert_notify_vitals",
            )
            c3, c4, c5 = st.columns(3)
            hr_min = c3.number_input(
                "Lowest normal resting HR (bpm)",
                min_value=20,
                max_value=200,
                value=int(profile.get("hr_min") or 45),
                step=1,
                key="alert_hr_min",
            )
            hr_max = c4.number_input(
                "Highest normal resting HR (bpm)",
                min_value=20,
                max_value=250,
                value=int(profile.get("hr_max") or 110),
                step=1,
                key="alert_hr_max",
            )
            sleep_min = c5.number_input(
                "Minimum normal sleep (hours)",
                min_value=0.0,
                max_value=24.0,
                value=float(profile.get("sleep_min_h") or 5.0),
                step=0.25,
                format="%.2f",
                key="alert_sleep_min",
            )
            st.markdown("**Voice and distress signal**")
            distress_phrase = st.text_input(
                "Distress phrase (spoken)",
                value=profile.get("distress_phrase") or "",
                placeholder="e.g. I am in danger, please help",
                help="Saying this phrase triggers the five-second SOS countdown.",
                key="alert_distress_phrase",
            )
            duress_code = st.text_input(
                "Duress code (typed)",
                value=profile.get("duress_code") or "",
                placeholder="e.g. mango45",
                help="A secret code you can type when speaking is unsafe. Keep it private.",
                key="alert_duress_code",
            )
            c6, c7 = st.columns(2)
            emergency_number = c6.text_input(
                "Local emergency number",
                value=profile.get("emergency_number") or "112",
                help="Used for the call button. Carolits does not call it automatically.",
                key="alert_emergency_number",
            )
            share_location = c7.toggle(
                "Include my location in alerts",
                value=bool(profile.get("share_location", True)),
                key="alert_share_location",
            )
            emergency_note = st.text_area(
                "Message included in every alert (optional)",
                value=profile.get("emergency_note") or "",
                placeholder="e.g. I live alone. Please call before coming over.",
                height=80,
                key="alert_emergency_note",
            )
            saved = st.form_submit_button(
                "Save alert settings",
                type="primary",
                icon=":material/save:",
                width="stretch",
                key="save_alert_settings",
            )

        if saved:
            if hr_min >= hr_max:
                st.error("The low heart-rate threshold must be below the high threshold.")
            else:
                db.save_profile(
                    {
                        **profile,
                        "monitor_enabled": int(monitor_enabled),
                        "checkin_enabled": int(checkin_enabled),
                        "checkin_deadline": deadline.strftime("%H:%M"),
                        "alert_cooldown_hours": int(cooldown),
                        "notify_vitals": int(notify_vitals),
                        "hr_min": int(hr_min),
                        "hr_max": int(hr_max),
                        "sleep_min_h": float(sleep_min),
                        "emergency_note": emergency_note.strip(),
                        "distress_phrase": distress_phrase.strip(),
                        "duress_code": duress_code.strip(),
                        "emergency_number": (emergency_number.strip() or "112"),
                        "share_location": int(share_location),
                    }
                )
                _queue_message("emergency", "success", "Alert settings saved.")
                st.rerun()

        st.caption(
            "Run `python worker.py` next to the app for checks while this page is "
            "closed. A hosted deployment should keep that process alive as a service."
        )
        st.code("python worker.py --interval 60", language="bash")
        if st.button(
            "Run automated checks now",
            key="run_alert_checks",
            icon=":material/play_arrow:",
        ):
            results = alerts.evaluate_rules(profile=profile, logs=logs)
            if results:
                _queue_message(
                    "emergency",
                    "success",
                    f"Recorded {len(results)} new alert(s). See the alert history below.",
                )
            elif not profile.get("monitor_enabled"):
                _queue_message(
                    "emergency",
                    "info",
                    "Monitoring is off, so no automated alert was evaluated.",
                )
            else:
                _queue_message(
                    "emergency",
                    "info",
                    "No new alert was due. Check-in and vitals are within the rules.",
                )
            st.rerun()


def _render_alert_history() -> None:
    st.subheader("Alert history and outbox", icon=":material/history:")
    items = db.list_alerts(limit=50)
    if not items:
        st.info(
            "No alerts yet. In simulation mode, test messages appear here without "
            "contacting anyone.",
            icon=":material/inbox:",
        )
        return

    alert_frame = pd.DataFrame(
        [
            {
                "When": _pretty_time(row["created_at"]),
                "Trigger": row["kind"].replace("_", " "),
                "Severity": row["severity"],
                "Status": row["status"],
                "Channels": row.get("channels") or "",
                "Recipients": row.get("recipients") or "",
            }
            for row in items
        ]
    )
    st.dataframe(alert_frame, hide_index=True, width="stretch")

    labels = {
        f"#{row['id']} · {row['kind'].replace('_', ' ')} · {_pretty_time(row['created_at'])}": row
        for row in items
    }
    selected_label = st.selectbox(
        "View the full message",
        list(labels),
        key="alert_message_choice",
    )
    selected = labels[selected_label]
    st.code(selected["message"], language="text")
    if selected.get("error"):
        st.error(selected["error"], icon=":material/error:")


# --------------------------------------------------------------------------- #
# Voice, distress code and location
# --------------------------------------------------------------------------- #
VOICE_PENDING_KEY = "voice_pending"
VOICE_SENT_KEY = "voice_sent"


def _render_location(profile: dict[str, Any]) -> None:
    st.subheader("My location", icon=":material/location_on:")
    with st.container(border=True):
        st.caption(
            "Share your current location only when you tap the button. It is added "
            "to SOS and safety messages so your contacts know where to find you. "
            "Carolits does not track you in the background."
        )
        result = location_component.location_input(key="location_share")
        shared = getattr(result, "location", None)
        if shared:
            db.save_location(
                float(shared["lat"]),
                float(shared["lon"]),
                shared.get("accuracy"),
            )
            _queue_message("emergency", "success", "Location shared and saved.")
            st.rerun()

        lat, lon = profile.get("last_lat"), profile.get("last_lon")
        if lat is None or lon is None:
            st.caption("No location shared yet.")
        else:
            st.caption(
                f"Last shared {_pretty_time(profile.get('last_location_at'))}: "
                f"{float(lat):.5f}, {float(lon):.5f}"
            )
            st.link_button(
                "Open in Google Maps",
                f"https://maps.google.com/?q={float(lat):.6f},{float(lon):.6f}",
                icon=":material/map:",
            )


def _queue_voice_request(transcript: str) -> None:
    text = (transcript or "").strip()
    if not text:
        return
    st.session_state[VOICE_PENDING_KEY] = {
        "transcript": text,
        "deadline": time_module.time() + 5,
    }
    st.session_state.pop(VOICE_SENT_KEY, None)


@st.fragment(run_every=1)
def _voice_countdown(profile: dict[str, Any], logs: list[dict[str, Any]]) -> None:
    pending = st.session_state.get(VOICE_PENDING_KEY)
    if not pending:
        return

    remaining = max(0, int(pending["deadline"] - time_module.time()))
    if remaining <= 0:
        if not st.session_state.get(VOICE_SENT_KEY):
            st.session_state[VOICE_SENT_KEY] = True
            result = alerts.send_voice_alert(
                pending["transcript"],
                profile=profile,
                logs=logs,
            )
            if result is None:
                _queue_message(
                    "emergency", "info", "The voice command was not a distress signal."
                )
            else:
                _queue_message(
                    "emergency",
                    "success" if result["status"] == "sent" else "warning",
                    f"Voice alert recorded with status **{result['status']}**.",
                    [
                        f"Recipients: {result['recipients']}",
                        f"Channels: {result['channels']}",
                        result.get("errors") or "",
                    ],
                )
        st.session_state.pop(VOICE_PENDING_KEY, None)
        st.rerun()

    st.warning(
        f"Voice SOS detected: “{pending['transcript']}”. "
        f"Sending in {remaining} seconds — cancel if this was a mistake.",
        icon=":material/mic:",
    )
    if st.button(
        "Cancel voice SOS",
        key="cancel_voice_sos",
        type="secondary",
        width="stretch",
    ):
        st.session_state.pop(VOICE_PENDING_KEY, None)
        st.rerun(scope="fragment")


def _render_voice(profile: dict[str, Any], logs: list[dict[str, Any]]) -> None:
    st.subheader("Voice command and distress signal", icon=":material/mic:")
    with st.container(border=True):
        st.caption(
            "Tap the microphone and say your distress phrase, or plain words like "
            "“I'm in danger”. You get five seconds to cancel. Speech recognition "
            "is handled by your browser; Carolits only receives the text transcript "
            "and interprets it locally, without an AI service."
        )
        voice = voice_component.voice_input(key="voice_command")
        transcript = getattr(voice, "transcript", None)
        if transcript:
            if alerts.voice_intent(transcript, profile) == "sos":
                _queue_voice_request(transcript)
            else:
                _queue_message(
                    "emergency",
                    "info",
                    f"Heard “{transcript}”, but it was not a distress command.",
                )
            st.rerun()

        typed = st.text_input(
            "Or type your distress code",
            key="distress_code_typed",
            help="Set the code in Alert rules and thresholds below.",
        )
        if st.button(
            "Send distress code",
            key="distress_code_send",
            icon=":material/key:",
            disabled=not typed.strip(),
        ):
            if alerts.voice_intent(typed, profile) == "sos":
                _queue_voice_request(typed)
            else:
                _queue_message(
                    "emergency", "warning", "That code does not match your distress signal."
                )
            st.rerun()

    _voice_countdown(profile, logs)


def _render_emergency(profile: dict[str, Any], logs: list[dict[str, Any]], today: date) -> None:
    _show_message("emergency")
    status = notifications.notification_status()
    contact_count = db.count_active_contacts()
    checkin = alerts.checkin_state(profile, today=today)

    st.subheader("Emergency and safety checks", icon=":material/emergency:")
    st.caption(
        "SOS and automatic alerts use the same contacts, SMS and email settings. "
        "Nothing is sent until live delivery is enabled."
    )

    if status["live"]:
        st.error(
            "Live delivery is ON. Any SOS, test or due automatic alert will contact "
            "your real emergency contacts.",
            icon=":material/campaign:",
        )
    else:
        st.info(
            "Simulation mode is ON. Alerts are recorded in the local outbox and no "
            "message leaves this machine. Set `CAROLITS_ALERTS_LIVE=true` only when "
            "you are ready to contact people.",
            icon=":material/science:",
        )

    status_columns = st.columns(4, border=True)
    status_columns[0].metric("Active contacts", contact_count)
    status_columns[1].metric("SMS", "Ready" if status["sms_configured"] else "Setup needed")
    status_columns[2].metric("Email", "Ready" if status["email_configured"] else "Setup needed")
    status_columns[3].metric("Monitoring", "On" if profile.get("monitor_enabled") else "Off")

    st.divider()
    emergency_number = (profile.get("emergency_number") or "112").strip() or "112"
    with st.container(border=True):
        st.markdown("**Need official help now?**")
        st.caption(
            "Carolits cannot contact the police directly. Call your local emergency "
            "number and tell them your location. Your SOS message already includes "
            "your last shared location when you have shared one."
        )
        st.link_button(
            f"Call emergency services ({emergency_number})",
            f"tel:{emergency_number}",
            icon=":material/call:",
            type="primary",
        )

    st.divider()
    _render_location(profile)

    st.divider()
    _render_voice(profile, logs)

    st.divider()
    st.subheader("SOS", icon=":material/sos:")
    with st.container(border=True):
        st.markdown("**Send an emergency message now**")
        st.caption(
            "This immediately messages every active contact on every enabled channel. "
            "Use it only when you need help."
        )
        sos_note = st.text_input(
            "What should they know? (optional)",
            placeholder="e.g. I have fallen and cannot get up.",
            key="sos_note",
        )
        sos_confirm = st.checkbox(
            "I understand this will contact every active emergency contact.",
            key="sos_confirm",
            disabled=not contact_count,
        )
        if st.button(
            "Send SOS now",
            key="sos_send",
            type="primary",
            icon=":material/sos:",
            width="stretch",
            disabled=not contact_count or not sos_confirm,
        ):
            result = alerts.send_sos(
                profile=profile,
                logs=logs,
                detail=sos_note.strip(),
            )
            if result is None:
                _queue_message(
                    "emergency",
                    "warning",
                    "An identical SOS was already recorded; nothing new was sent.",
                )
            else:
                kind = "success" if result["status"] == "sent" else "warning"
                _queue_message(
                    "emergency",
                    kind,
                    f"SOS recorded with status **{result['status']}**.",
                    [
                        f"Recipients: {result['recipients']}",
                        f"Channels: {result['channels']}",
                        result.get("errors") or "",
                    ],
                )
            st.rerun()

        if contact_count:
            test_confirm = st.checkbox(
                "Confirm a live test message (only needed when live delivery is on).",
                key="test_confirm",
                value=not status["live"],
                disabled=not status["live"],
            )
        else:
            test_confirm = False
        if st.button(
            "Send test alert",
            key="send_test_alert",
            icon=":material/outgoing_mail:",
            disabled=not contact_count or (status["live"] and not test_confirm),
        ):
            result = alerts.send_test(profile=profile, logs=logs)
            if result is None:
                _queue_message("emergency", "warning", "The test alert was not recorded.")
            else:
                _queue_message(
                    "emergency",
                    "success" if result["status"] == "sent" else "info",
                    f"Test alert recorded with status **{result['status']}**.",
                    [
                        f"Recipients: {result['recipients']}",
                        f"Channels: {result['channels']}",
                        result.get("errors") or "",
                    ],
                )
            st.rerun()

    st.divider()
    st.subheader("Daily check-in", icon=":material/check_circle:")
    with st.container(border=True):
        if not checkin["enabled"]:
            st.info(
                "Daily check-in is off. Turn it on in Alert rules and thresholds "
                "to get a reminder deadline and a missed check-in alert.",
                icon=":material/schedule:",
            )
        else:
            if checkin["checked_in"]:
                st.success(
                    f"Checked in today at {_pretty_time(checkin['checked_in_at'])}.",
                    icon=":material/check_circle:",
                )
            elif checkin["overdue"]:
                st.warning(
                    f"The {checkin['deadline']} deadline has passed and there is no "
                    "check-in today. The worker may already have alerted your contacts.",
                    icon=":material/schedule:",
                )
            else:
                st.info(
                    f"Check in by {checkin['deadline']} today. If you miss the "
                    "deadline, your contacts can be alerted.",
                    icon=":material/schedule:",
                )

            checkin_note = st.text_input(
                "Note for your check-in (optional)",
                key="checkin_note",
            )
            if st.button(
                "I'm safe — check in",
                key="checkin_button",
                type="primary",
                icon=":material/check_circle:",
                width="stretch",
            ):
                db.record_checkin(today.isoformat(), checkin_note.strip())
                _queue_message("emergency", "success", "Check-in recorded for today.")
                st.rerun()

            recent_checkins = db.list_checkins(limit=5)
            if recent_checkins:
                st.caption(
                    "Recent check-ins: "
                    + " · ".join(
                        f"{row['day']} {_pretty_time(row['checked_in_at'])}"
                        for row in recent_checkins
                    )
                )

    st.divider()
    _render_contacts()
    st.divider()
    _render_alert_settings(profile, logs)
    st.divider()
    _render_alert_history()


# --------------------------------------------------------------------------- #
# Install help
# --------------------------------------------------------------------------- #
def _render_install_help() -> None:
    with st.expander("Install Carolits on your phone or desktop", icon=":material/install_mobile:"):
        st.markdown(
            "Carolits is an installable web app. Install it once, then open it from "
            "your home screen like any other app."
        )
        st.markdown(
            "1. Open the install page in Chrome, Edge or Safari.\n"
            "2. Choose **Install app** (desktop/Android) or **Add to Home Screen** "
            "(iPhone/iPad).\n"
            "3. Launch Carolits from the new icon."
        )
        st.link_button(
            "Open the install page",
            "/app/static/start.html",
            icon=":material/open_in_new:",
            type="primary",
        )
        st.caption(
            "The install shell needs the Carolits server to be running. Keep the "
            "server and, for background alerts, `worker.py` alive."
        )
        st.code(f"{fitbit.base_url()}/app/static/start.html", language="text")


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #
db.init_db()
_handle_fitbit_callback()
profile = db.get_profile()
logs = db.list_logs()
frame = _load_frame(logs)

today = date.today()
streak = metrics.streak([log["day"] for log in logs], today)
active_contacts = db.count_active_contacts()
checkin = alerts.checkin_state(profile, today=today)
notification_state = notifications.notification_status()

st.title("Carolits", icon=":material/monitor_heart:")
st.caption(
    "Body function monitor · weight, fuel, hydration, sleep, movement and a safety "
    "net for the people who care about you."
)
with st.container(horizontal=True):
    st.badge(
        f"{streak}-day streak",
        icon=":material/local_fire_department:",
        color="green",
    )
    st.badge(
        today.strftime("%A, %d %B %Y"),
        icon=":material/calendar_today:",
        color="blue",
    )
    if active_contacts:
        st.badge(
            f"{active_contacts} emergency contact{'s' if active_contacts != 1 else ''}",
            icon=":material/contacts:",
            color="green",
        )
    else:
        st.badge(
            "No emergency contacts",
            icon=":material/person_add:",
            color="orange",
        )
    if profile.get("monitor_enabled"):
        st.badge(
            "Safety checks on",
            icon=":material/health_and_safety:",
            color="green",
        )
    else:
        st.badge(
            "Safety checks off",
            icon=":material/health_and_safety:",
            color="gray",
        )
    if notification_state["live"]:
        st.badge(
            "Live alerts",
            icon=":material/campaign:",
            color="red",
        )
    else:
        st.badge(
            "Alert simulation",
            icon=":material/science:",
            color="blue",
        )

flash = st.session_state.pop("flash", None)
if flash:
    st.toast(flash, icon=":material/check_circle:")

dashboard_tab, log_tab, watch_tab, emergency_tab, history_tab, settings_tab = st.tabs(
    [
        ":material/dashboard: Dashboard",
        ":material/edit_note: Log a day",
        ":material/watch: Watch & sync",
        ":material/emergency: Emergency",
        ":material/history: History",
        ":material/settings: Settings",
    ],
    key="main_tabs",
    on_change="rerun",
)

if dashboard_tab.open:
    if not logs:
        st.info(
            "Welcome to Carolits. Log your first day, or load two weeks of demo "
            "data to see how the dashboard works.",
            icon=":material/monitor_heart:",
        )
        if st.button(
            "Load 14 days of demo data",
            type="primary",
            icon=":material/auto_awesome:",
            key="load_demo_data",
        ):
            _seed_demo_data()
            _flash("Demo data loaded.")
            st.rerun()
        st.caption("You can also add your first entry in the Log a day tab.")
    else:
        _render_dashboard(logs, frame, profile, today)

if log_tab.open:
    _render_log_form(today)

if watch_tab.open:
    _render_watch_sync(today)

if emergency_tab.open:
    _render_emergency(profile, logs, today)

if history_tab.open:
    _render_history(logs, frame, today)

if settings_tab.open:
    _render_settings(profile)

# Keep a pending voice SOS alive if the user navigates away from Emergency:
# the fragment must still tick down (and offer Cancel) on every other tab.
if not emergency_tab.open and st.session_state.get(VOICE_PENDING_KEY):
    _voice_countdown(profile, logs)

st.space("large")
st.caption(
    "Carolits · Body function monitor · Data stays local in `carolits.db`. "
    "Watch tokens stay in that file too. Back it up any time from the History tab."
)
