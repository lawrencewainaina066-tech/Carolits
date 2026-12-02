# Carolits

**Monitor the body function.** Carolits is a calm, private dashboard for the
numbers that describe how your body is doing: weight, calories, water, sleep,
steps, workouts and resting heart rate.

Built with [Streamlit](https://streamlit.io), pandas and SQLite. Everything runs
locally and your data stays on your machine.

## What it does

- **Daily log** — record weight, calories, water, sleep, steps, workout minutes,
  resting heart rate and notes. Backfill any earlier day, and edit a day by
  picking it again.
- **Dashboard** — latest weight, BMI, calories left for today, logging streak,
  and progress bars for today's calorie, water, sleep and step goals.
- **Weekly glance** — averages for the last seven days, compared with the week
  before, plus workout minutes and resting heart rate.
- **Trends** — weight, calories, steps, water and sleep charts with dashed goal
  lines. Charts are built with Apache ECharts, follow the app theme, and animate
  as your data changes.
- **History** — a sortable table of every logged day, a one-click CSV export,
  and a confirmation-protected delete.
- **Settings** — your profile, height for BMI, goal weight and daily goals.

## Quick start

Requirements: Python 3.10 or newer.

```bash
git clone https://github.com/lawrencewainaina066-tech/Carolits.git
cd Carolits

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
# source .venv/bin/activate

pip install -r requirements.txt
streamlit run app.py
```

Streamlit opens the app at <http://localhost:8501>. On the empty dashboard, choose
**Load 14 days of demo data** to explore every view immediately.

## How to use it

1. Open **Settings**, add your height and adjust your daily goals.
2. Open **Log a day**, fill in what you tracked, and save.
3. Return to **Dashboard** to see today's goals and your trends build up.
4. Download a CSV from **History** whenever you want a backup.

Fields you leave empty are simply not recorded. A day with no values at all is
removed instead of being stored as an empty row.

## Project layout

```
app.py                  Streamlit UI, ECharts specs and page layout
db.py                   SQLite schema and CRUD helpers
metrics.py              BMI, streak and average calculations
tests/test_app.py       AppTest checks for dashboard, forms and history
tests/test_db.py        Persistence tests
tests/test_metrics.py   Pure calculation tests
.streamlit/config.toml  Dark emerald theme and chart palette
requirements.txt        Runtime dependencies
```

## Data and privacy

Data is stored in `carolits.db` next to the app. The file is git-ignored, so it
is never committed. Nothing is sent to a server, and there is no account or
login.

To keep the database somewhere else, set `CAROLITS_DB` before starting the app:

```bash
# Windows PowerShell
$env:CAROLITS_DB = "D:\health\carolits.db"
streamlit run app.py
```

```bash
# macOS / Linux
CAROLITS_DB=~/health/carolits.db streamlit run app.py
```

The CSV export in **History** is the simplest backup. Copy `carolits.db` itself
if you want to move the full database.

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite covers the persistence layer, BMI/streak/average calculations, and the
Streamlit UI through `st.testing.v1.AppTest` (empty state, demo data, logging a
day, BMI unlock, history and deletion).

## Design notes

- Streamlit 1.68 native UI: tabs, metric cards, bordered columns, badges,
  `st.grid`, Material Symbols icons, and `st.echarts_chart`.
- Theme tokens live in `.streamlit/config.toml`; no custom CSS or HTML is used.
- Every chart and the history table include accessible `alt` text.
- The layout uses at most four columns per row and stacks cleanly on phones.

## Disclaimer

Carolits is a personal tracking tool, not a medical device or a source of medical
advice. Talk to a qualified professional about health decisions.
