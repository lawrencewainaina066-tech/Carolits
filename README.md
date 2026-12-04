# Carolits

**Monitor the body function, with a safety net for the people who care about you.**
Carolits is a calm, private dashboard for weight, calories, water, sleep, steps,
workouts and resting heart rate. It also syncs watch data, checks in on you, and
can alert your emergency contacts when you need help.

Built with [Streamlit](https://streamlit.io), pandas and SQLite. It runs on your
own machine or server, and health data stays in a local database unless you
choose to sync a watch or enable live alerts.

## What it does

- **Daily log** — record weight, calories, water, sleep, steps, workout minutes,
  resting heart rate and notes. Backfill an earlier day, or edit a day by picking
  it again.
- **Dashboard** — latest weight, BMI, calories left for today, logging streak and
  progress bars for today's goals.
- **Weekly glance and trends** — averages compared with the week before, plus
  charts for weight, calories, steps, water and sleep with goal lines.
- **History** — a sortable table of every logged day, a one-click CSV export and
  a confirmation-protected delete.
- **Watch and sync** — Fitbit cloud sync, Apple Health export import, CSV/JSON
  imports for other watches, and a demo watch for exploring the app.
- **Emergency contacts** — add the people Carolits should reach, choose SMS
  and/or email for each person, and set their priority.
- **SOS and tests** — a large SOS button, a clearly-labelled test message, and a
  local outbox showing exactly what would be sent.
- **Daily check-in and vital checks** — alert contacts if a check-in is missed or
  if today's resting heart rate or sleep is outside your chosen range.
- **Voice and duress signal** — say a distress phrase or type a private code.
  Carolits shows a five-second cancellable countdown before alerting contacts.
- **One-tap location sharing** — share a location only when you tap the button.
  The last shared location is added to alerts as a Google Maps link.
- **Installable app** — install Carolits on Android, iPhone/iPad or desktop from
  the browser, with an app icon and a standalone window.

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

Streamlit opens the app at <http://localhost:8501>. On an empty dashboard, choose
**Load 14 days of demo data** to explore every view immediately.

Static serving is already enabled in `.streamlit/config.toml`, so the install
page, manifest, icons and service worker are available at:

<http://localhost:8501/app/static/start.html>

## Install Carolits on your phone or desktop

1. Keep the Carolits server running.
2. Open <http://localhost:8501/app/static/start.html> in Chrome, Edge or Safari.
3. On desktop or Android, choose **Install app**. On iPhone/iPad, use
   **Share → Add to Home Screen**.
4. Launch Carolits from the new icon.

The service worker caches the install shell, so the app can show a friendly
offline screen. The Streamlit app itself still needs the server: Carolits does
not run health tracking or send alerts while the server is unreachable.

When using a phone or another computer, open the server through its LAN address
or a hosted HTTPS URL, not `localhost`. Install and browser safety features
(microphone, location, service workers) generally require HTTPS away from
localhost.

## Set up the safety features

1. Open **Emergency** and add at least one person under **Emergency contacts**.
   Give them a phone number and/or email address and enable the channels you
   want Carolits to use.
2. Open **Alert rules and thresholds** and choose:
   - whether automated checks and a daily check-in are enabled;
   - the check-in deadline and alert cooldown;
   - heart-rate and sleep limits;
   - your emergency number (used for the phone call button);
   - whether to include your last shared location.
3. Send a **test alert** while Carolits is in simulation mode. Confirm the
   message, channels and recipients in **Alert history and outbox**.
4. Only after testing, configure live delivery and set
   `CAROLITS_ALERTS_LIVE=true`. Treat every SOS and test as a real message from
   then on.
5. Run the background worker if you want missed check-ins and vital alerts to be
   detected while the app is closed:

   ```bash
   python worker.py --interval 60
   ```

Automated checks do nothing unless monitoring is enabled, the relevant rule is
enabled, and at least one active contact exists.

### What can trigger an alert

| Trigger | When it happens |
| --- | --- |
| `sos` | You press **Send SOS now**, say a distress command, or enter your duress code. |
| `test` | You press **Send test alert** to check your setup. |
| `missed_checkin` | The daily check-in deadline passes without a check-in. |
| `vitals` | Today's resting heart rate or sleep is outside your configured range. |

Every message includes your name, the reason, the time, recent readings, your
optional note and your last shared location when location sharing is on. SMS and
email use the same plain-text message. Contact details in the outbox are masked.
Automated check-in and vital alerts are deduplicated, so a worker that runs every
minute cannot send the same alert repeatedly; the cooldown setting controls when
a new alert may be sent.

### Simulation mode and live delivery

Carolits is safe by default. It will **not** send a real SMS or email unless both
of these are true:

- `CAROLITS_ALERTS_LIVE` is set to `1`, `true`, `yes` or `on`;
- the required delivery credentials are configured.

Without the live flag, every alert is stored as `simulated` in the local outbox.
The history still shows the channels and masked recipients that *would* have been
used. Live statuses are `sent`, `partial`, `failed`, `no_channels` and
`no_contacts`.

### SMS with Twilio

Create a Twilio account, buy or verify a sender, then set:

```bash
CAROLITS_TWILIO_ACCOUNT_SID=AC...
CAROLITS_TWILIO_AUTH_TOKEN=...
CAROLITS_TWILIO_FROM=+15551234567
```

`CAROLITS_TWILIO_FROM` may also be a Messaging Service SID beginning with `MG`.
SMS is only attempted when the flag and all three values are present.

### Email with SMTP

```bash
CAROLITS_SMTP_HOST=smtp.example.com
CAROLITS_SMTP_PORT=587
CAROLITS_SMTP_USER=you@example.com
CAROLITS_SMTP_PASSWORD=...
CAROLITS_SMTP_FROM=Carolits <you@example.com>
CAROLITS_SMTP_TLS=true
```

The port defaults to `587` and TLS defaults to `true`. Authentication is used
when `CAROLITS_SMTP_USER` is set. SMTP is only attempted when live delivery is on
and the host and sender are configured.

### Voice command and duress code

In **Emergency → Alert rules and thresholds**, set:

- a **distress phrase**, such as “I am in danger, please help”;
- a **duress code**, such as `mango45`, for situations where speaking is unsafe.

Tap **Start listening** and say the phrase. Speech recognition is handled by the
browser through the Web Speech API, which may use the browser vendor's speech
service under that vendor's privacy policy. Carolits receives only the text
transcript, interprets it locally and does not send it to an AI service. Clear
English words such as “SOS”, “help”, “danger”, “emergency” and “attack” also
trigger the countdown. A typed duress code must match exactly; a configured
phrase matches anywhere in the sentence.

A five-second countdown appears after a recognized command, with a **Cancel voice
SOS** button. If it is not cancelled, Carolits sends the same SOS alert as the
emergency button. Voice input needs microphone permission, a supported browser
(Chrome, Edge or Safari) and HTTPS when the app is not on localhost.

Voice recognition can miss words, mis-hear normal speech or trigger on a false
positive. The countdown is there to give you a chance to stop an accidental alert.

### Location sharing

Open **Emergency → My location** and tap **Share my location now**. The browser
asks for permission and sends the coordinates only for that tap. Carolits stores
the last shared point in the local database and shows an **Open in Google Maps**
link.

When **Include my location in alerts** is on, the last shared point and a
`maps.google.com` link are included in SOS and safety messages. Location is
captured only when you ask; there is no background tracking, no continuous live
location and no Google Maps API key to configure. Accuracy and freshness depend
on the device and when you last shared.

### Emergency services

The **Call emergency services** button opens the phone dialer with the local
number from your settings (for example `112`, `911` or `999`). Carolits cannot
place that call, contact the police directly, or promise that a public emergency
service will receive an SMS or email. In immediate danger, call the official
emergency number yourself and tell them where you are.

## Watch and health-data sources

Carolits does not read a watch directly over Bluetooth. It supports the common
paths below instead.

### Fitbit cloud sync

Create an app in the [Fitbit developer console](https://dev.fitbit.com/apps) and
set:

```bash
CAROLITS_FITBIT_CLIENT_ID=...
CAROLITS_FITBIT_CLIENT_SECRET=...
CAROLITS_BASE_URL=https://carolits.example.com
```

Register `{CAROLITS_BASE_URL}/` as the redirect URI in Fitbit. If you use a
different callback, set `CAROLITS_FITBIT_REDIRECT_URI` explicitly. Then open
**Watch & sync → Fitbit → Connect Fitbit**. The app stores tokens in the local
SQLite database and syncs steps, sleep, resting heart rate, weight and active
minutes for the last seven days.

Fitbit requires the Carolits server to be reachable over HTTPS at the URL you
registered. Keep the client secret out of the repository.

### Apple Health

On iPhone, open **Health → profile picture → Export All Health Data**, then
upload the resulting ZIP (or `export.xml`) in **Watch & sync**. Carolits streams
the XML locally and aggregates steps, sleep, workouts, resting heart rate and
weight into daily readings.

Apple Health can contain data from several devices and apps, so totals can be
higher than a single watch. The import warns you about this.

### CSV or JSON from another watch

Garmin, Samsung, Withings and other exporters work when they can produce a table
with a date column. Upload a `.csv` or `.json` file in **Watch & sync**. Recognised
date columns include `date`, `day`, `datetime`, `timestamp` and `start_date`.

Recognised metric columns and aliases include:

- weight: `weight`, `weight_kg`, `body_mass`, `weight_lb`/`weight_lbs`;
- sleep: `sleep`, `sleep_h`, `sleep_hours`, `hours_slept`, `sleep_minutes`;
- steps: `steps`, `step_count`;
- workout/active minutes: `workout_min`, `workout_minutes`, `active_minutes`,
  `exercise_minutes`;
- resting heart rate: `resting_hr`, `resting_heart_rate`, `rhr`, `heart_rate`.

A JSON file can be a list of rows or an object containing a list. Imported values
fill only days that do not already have manual readings, so your own log wins.

### Demo watch

Choose **Sync demo watch** to generate a few days of plausible readings. This is
for exploring the dashboard, not for real tracking.

## Configuration reference

| Variable | Purpose |
| --- | --- |
| `CAROLITS_DB` | Path to the SQLite database. Defaults to `carolits.db` next to the app. |
| `CAROLITS_ALERTS_LIVE` | Set to a truthy value only when real SMS/email may be sent. |
| `CAROLITS_TWILIO_ACCOUNT_SID` | Twilio account SID for SMS. |
| `CAROLITS_TWILIO_AUTH_TOKEN` | Twilio auth token for SMS. |
| `CAROLITS_TWILIO_FROM` | Twilio phone number or `MG...` Messaging Service SID. |
| `CAROLITS_SMTP_HOST` | SMTP server host for email. |
| `CAROLITS_SMTP_PORT` | SMTP port, default `587`. |
| `CAROLITS_SMTP_USER` | SMTP login name, optional. |
| `CAROLITS_SMTP_PASSWORD` | SMTP password, optional. |
| `CAROLITS_SMTP_FROM` | From address for alert email. |
| `CAROLITS_SMTP_TLS` | Start TLS, default `true`. |
| `CAROLITS_BASE_URL` | Public base URL used for the Fitbit redirect. |
| `CAROLITS_FITBIT_CLIENT_ID` | Fitbit developer app client ID. |
| `CAROLITS_FITBIT_CLIENT_SECRET` | Fitbit developer app client secret. |
| `CAROLITS_FITBIT_REDIRECT_URI` | Optional callback override; default is `{CAROLITS_BASE_URL}/`. |
| `CAROLITS_FITBIT_API_BASE` | Optional API base override for a proxy or test server. |

Keep credentials in environment variables or a secret manager, never in Git.
`carolits.db`, SQLite journals and `.streamlit/secrets.toml` are already ignored.

## Project layout

```text
app.py                  Streamlit UI, dashboard, logs, safety controls and alerts
alerts.py               SOS, check-in, vitals, voice rules and deduplication
db.py                   SQLite schema, migrations and CRUD helpers
notifications.py        Twilio, SMTP, simulation mode and masked recipients
fitbit.py               Fitbit OAuth, token refresh and cloud sync
watch_sync.py           Apple Health, CSV, JSON and demo imports
sync_types.py           Shared sync result type and audit recording
voice_component.py      Browser Web Speech component (Custom Components v2)
location_component.py   Browser one-tap geolocation component
pwa.py                  Manifest and service-worker injection
worker.py               Standalone background alert checker
static/                 Install shell, manifest, service worker and icons
tools/make_icons.py     Generates the PWA icons
tests/                  App, database, metrics, alerts, delivery and sync tests
.streamlit/config.toml  Theme and static serving
requirements.txt        Runtime dependencies
```

## Data, privacy and security

- Health logs, contacts, alert history and watch tokens are stored in the local
  SQLite file. The database is not encrypted. Protect the file, its backups and
  the machine or server that holds it.
- Carolits has no account or login system. Do not expose it directly to the
  public internet. Put it behind HTTPS and authentication (for example a reverse
  proxy with a login) before using it outside your own trusted network.
- Nothing is sent to a Carolits cloud service. Data leaves the machine only when
  you import from or sync with a provider, when a live alert is delivered, or
  when your browser calls a service such as Google Maps.
- Voice transcripts are interpreted locally by simple keyword and phrase rules.
- Live alerts can reveal health information, your note, your contacts and your
  last shared location. Only enable live delivery for people you trust.
- To keep the database somewhere else, set `CAROLITS_DB` before starting the app
  and the worker:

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
if you want to move the full database, including contacts and sync tokens.

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite covers persistence and migrations, BMI/streak/average calculations,
alert rules, voice and location messages, delivery simulation, watch imports,
Fitbit helpers and the Streamlit UI through `st.testing.v1.AppTest`.

## Design notes

- Streamlit 1.68 native UI: tabs, metric cards, bordered containers, badges,
  `st.grid`, Material Symbols icons and `st.echarts_chart`.
- Theme tokens live in `.streamlit/config.toml`; no global custom CSS.
- Voice and geolocation use Custom Components v2 because browsers own those
  permissions and Streamlit has no native equivalent.
- Every chart and the history table include accessible `alt` text.
- The layout uses at most four columns per row and stacks cleanly on phones.
- The service worker controls only `/app/static/`; the Streamlit app loads fresh
  data and is never cached as stale health information.

## Limitations

- Carolits is a personal tracking and notification tool, **not a medical device**
  and not a source of medical advice.
- SMS, email and network delivery are best-effort. A phone can be off, a provider
  can fail, or the server can be offline. Do not rely on Carolits as your only
  way to get help.
- Background checks require the worker process and a reachable server. A PWA
  installation does not make the Python app run on its own.
- Voice recognition and location accuracy vary by device, language and
  environment. Shared locations may be stale or approximate.
- Carolits does not contact police or emergency services automatically. It
  messages your contacts and provides a phone dialer button.
