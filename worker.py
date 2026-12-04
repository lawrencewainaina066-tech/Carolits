"""Background safety monitor for Carolits.

Run this next to the web app so missed check-ins and out-of-range vitals are
still detected when nobody has the app open:

    python worker.py

It reads the same SQLite database as the app (``CAROLITS_DB`` is respected) and
prints a line whenever an alert is queued.
"""

from __future__ import annotations

import argparse
import time

import alerts
import db


def main() -> None:
    parser = argparse.ArgumentParser(description="Carolits emergency alert worker")
    parser.add_argument(
        "--interval",
        type=int,
        default=60,
        help="Seconds between rule checks (default: 60)",
    )
    args = parser.parse_args()

    db.init_db()
    print("Carolits alert worker started. Press Ctrl+C to stop.", flush=True)

    while True:
        try:
            results = alerts.evaluate_rules()
            for result in results:
                print(
                    f"[{result['created_at']}] {result['kind']} → "
                    f"{result['status']} ({result['recipients']})",
                    flush=True,
                )
        except KeyboardInterrupt:
            print("\nCarolits alert worker stopped.", flush=True)
            break
        except Exception as exc:  # noqa: BLE001 - keep the monitor alive
            print(f"Alert check failed: {exc}", flush=True)
        time.sleep(max(5, args.interval))


if __name__ == "__main__":
    main()
