"""Carolits — monitor your body function in one calm dashboard.

Run locally with:

    streamlit run app.py
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any

import pandas as pd
import streamlit as st

import db
import metrics

st.set_page_config(
    page_title="Carolits · Body function monitor",
    page_icon=":material/monitor_heart:",
    layout="wide",
)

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
    data = frame.dropna(subset=[column]).tail(limit).copy()
    data["day_label"] = data["day"].dt.strftime("%d %b")
    return data[["day_label", column]]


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
        name = s1.text_input("Name", value=profile.get("name") or "")
        sex = s2.selectbox("Sex", SEX_OPTIONS, index=sex_index)
        age = s3.number_input(
            "Age",
            min_value=0,
            max_value=120,
            value=int(profile["age"]) if profile.get("age") else 0,
            step=1,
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
        )
        goal_water = s7.number_input(
            "Water (L)",
            min_value=0.0,
            max_value=20.0,
            value=float(_goal(profile, "goal_water_l")),
            step=0.1,
            format="%.1f",
        )
        goal_sleep = s8.number_input(
            "Sleep (h)",
            min_value=0.0,
            max_value=24.0,
            value=float(_goal(profile, "goal_sleep_h")),
            step=0.25,
            format="%.2f",
        )
        goal_steps = s9.number_input(
            "Steps",
            min_value=0,
            max_value=200000,
            value=int(_goal(profile, "goal_steps")),
            step=500,
        )

        saved = st.form_submit_button(
            "Save profile and goals",
            type="primary",
            icon=":material/save:",
            width="stretch",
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
            "next to the app. Nothing leaves this machine. Download a CSV from the "
            "History tab whenever you want a backup."
        )
        st.caption(f"Database path: `{db.db_path()}`")


# --------------------------------------------------------------------------- #
# Page
# --------------------------------------------------------------------------- #
db.init_db()
profile = db.get_profile()
logs = db.list_logs()
frame = _load_frame(logs)

today = date.today()
streak = metrics.streak([log["day"] for log in logs], today)

st.title("Carolits", icon=":material/monitor_heart:")
st.caption(
    "Body function monitor · weight, fuel, hydration, sleep and movement in one calm place."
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

flash = st.session_state.pop("flash", None)
if flash:
    st.toast(flash, icon=":material/check_circle:")

dashboard_tab, log_tab, history_tab, settings_tab = st.tabs(
    [
        ":material/dashboard: Dashboard",
        ":material/edit_note: Log a day",
        ":material/history: History",
        ":material/settings: Settings",
    ],
    key="main_tabs",
    on_change="rerun",
)

with dashboard_tab:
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
        ):
            _seed_demo_data()
            _flash("Demo data loaded.")
            st.rerun()
        st.caption("You can also add your first entry in the Log a day tab.")
    else:
        _render_dashboard(logs, frame, profile, today)

with log_tab:
    _render_log_form(today)

if history_tab.open:
    _render_history(logs, frame, today)

with settings_tab:
    _render_settings(profile)

st.space("large")
st.caption(
    "Carolits · Body function monitor · Data stays local in `carolits.db`. "
    "Back it up any time from the History tab."
)
