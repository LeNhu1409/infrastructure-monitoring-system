
#!/usr/bin/env python3
"""Lightweight HTTP workload for the N4.7 AWS Cloud demo."""

import logging
import time
from datetime import datetime
from urllib.request import urlopen
from zoneinfo import ZoneInfo

TARGET_URL = "http://127.0.0.1/"
TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")

LOW_INTERVAL = 30       # One request every 30 seconds
NORMAL_INTERVAL = 1     # One request every second
REQUEST_TIMEOUT = 5
SUMMARY_INTERVAL = 60


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
)


def current_mode():
    hour = datetime.now(TIMEZONE).hour

    if 7 <= hour < 22:
        return "NORMAL", NORMAL_INTERVAL

    return "LOW", LOW_INTERVAL


def send_request():
    started = time.monotonic()

    with urlopen(TARGET_URL, timeout=REQUEST_TIMEOUT) as response:
        status = response.status
        response.read(1024)

    return status, time.monotonic() - started


def main():
    logging.info("Workload started; target=%s; timezone=%s",
                 TARGET_URL, TIMEZONE)

    current_mode_name = None
    total_requests = 0
    failed_requests = 0
    last_summary = time.monotonic()

    while True:
        mode, interval = current_mode()

        if mode != current_mode_name:
            current_mode_name = mode
            logging.info("Mode changed: %s; interval=%ss", mode, interval)

        try:
            status, duration = send_request()
            total_requests += 1
        except Exception as exc:
            failed_requests += 1
            logging.warning("Request failed: %s", exc)

        now = time.monotonic()

        if now - last_summary >= SUMMARY_INTERVAL:
            logging.info(
                "Summary: mode=%s requests=%d failures=%d",
                current_mode_name,
                total_requests,
                failed_requests,
            )
            total_requests = 0
            failed_requests = 0
            last_summary = now

        time.sleep(interval)


if __name__ == "__main__":
    main()
