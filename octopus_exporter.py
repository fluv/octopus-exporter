#!/usr/bin/env python3
"""Prometheus exporter for Octopus Energy Kraken API.

Polls electricity and gas consumption from the Octopus REST API and exposes
Prometheus metrics on :9097/metrics. Works with standard smart meter data
(30-minute resolution) and Home Mini data (~30-second resolution).

Environment variables:
  OCTOPUS_API_KEY            API key from octopus.energy account dashboard (required)
  OCTOPUS_ELECTRICITY_MPAN   Electricity meter MPAN (required for electricity)
  OCTOPUS_ELECTRICITY_SERIAL Electricity meter serial number (required for electricity)
  OCTOPUS_GAS_MPRN           Gas meter MPRN (optional)
  OCTOPUS_GAS_SERIAL         Gas meter serial number (optional)
  SCRAPE_INTERVAL            Seconds between API polls (default: 60)
  PORT                       HTTP port for /metrics (default: 9097)
  LOOKBACK_MINUTES           Minutes of history to fetch per scrape (default: 30)
"""

import logging
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Lock
from typing import Any
from urllib.request import Request, urlopen
from urllib.parse import urlencode
import json
import base64
from datetime import datetime, timezone, timedelta

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(message)s",
    stream=sys.stderr,
)
log = logging.getLogger(__name__)

API_BASE = "https://api.octopus.energy/v1"
PORT = int(os.environ.get("PORT", "9097"))
SCRAPE_INTERVAL = int(os.environ.get("SCRAPE_INTERVAL", "60"))
LOOKBACK_MINUTES = int(os.environ.get("LOOKBACK_MINUTES", "30"))

API_KEY = os.environ.get("OCTOPUS_API_KEY", "")
ELEC_MPAN = os.environ.get("OCTOPUS_ELECTRICITY_MPAN", "")
ELEC_SERIAL = os.environ.get("OCTOPUS_ELECTRICITY_SERIAL", "")
GAS_MPRN = os.environ.get("OCTOPUS_GAS_MPRN", "")
GAS_SERIAL = os.environ.get("OCTOPUS_GAS_SERIAL", "")

_lock = Lock()
_state: dict[str, Any] = {
    "elec_consumption_kwh": None,
    "elec_interval_start": None,
    "elec_interval_end": None,
    "gas_consumption_m3": None,
    "gas_interval_start": None,
    "gas_interval_end": None,
    "last_scrape_success": 0,
    "last_scrape_duration": 0.0,
    "scrape_count": 0,
    "error_count": 0,
}


def _auth_header() -> dict[str, str]:
    token = base64.b64encode(f"{API_KEY}:".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def _get(path: str, params: dict[str, str] | None = None) -> Any:
    url = f"{API_BASE}{path}"
    if params:
        url = f"{url}?{urlencode(params)}"
    req = Request(url, headers=_auth_header())
    with urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def _fetch_latest(fuel: str, mpan_or_mprn: str, serial: str) -> dict[str, Any] | None:
    """Fetch the most recent consumption reading."""
    if fuel == "electricity":
        path = f"/electricity-meter-points/{mpan_or_mprn}/meters/{serial}/consumption/"
    else:
        path = f"/gas-meter-points/{mpan_or_mprn}/meters/{serial}/consumption/"

    period_from = (datetime.now(timezone.utc) - timedelta(minutes=LOOKBACK_MINUTES)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    params = {"order_by": "-period", "page_size": "1", "period_from": period_from}
    data = _get(path, params)
    results = data.get("results", [])
    if results:
        return results[0]
    return None


def _scrape() -> None:
    start = time.monotonic()
    errors = 0
    updates: dict[str, Any] = {}

    if ELEC_MPAN and ELEC_SERIAL:
        try:
            reading = _fetch_latest("electricity", ELEC_MPAN, ELEC_SERIAL)
            if reading:
                updates["elec_consumption_kwh"] = float(reading["consumption"])
                updates["elec_interval_start"] = reading.get("interval_start", "")
                updates["elec_interval_end"] = reading.get("interval_end", "")
                log.debug("electricity: %.4f kWh (%s–%s)",
                          updates["elec_consumption_kwh"],
                          updates["elec_interval_start"],
                          updates["elec_interval_end"])
        except Exception as e:
            log.warning("electricity fetch failed: %s", e)
            errors += 1

    if GAS_MPRN and GAS_SERIAL:
        try:
            reading = _fetch_latest("gas", GAS_MPRN, GAS_SERIAL)
            if reading:
                updates["gas_consumption_m3"] = float(reading["consumption"])
                updates["gas_interval_start"] = reading.get("interval_start", "")
                updates["gas_interval_end"] = reading.get("interval_end", "")
                log.debug("gas: %.4f m³ (%s–%s)",
                          updates["gas_consumption_m3"],
                          updates["gas_interval_start"],
                          updates["gas_interval_end"])
        except Exception as e:
            log.warning("gas fetch failed: %s", e)
            errors += 1

    duration = time.monotonic() - start
    with _lock:
        _state.update(updates)
        _state["last_scrape_duration"] = duration
        _state["last_scrape_success"] = 1 if errors == 0 else 0
        _state["scrape_count"] = _state.get("scrape_count", 0) + 1
        _state["error_count"] = _state.get("error_count", 0) + errors


def _render() -> bytes:
    with _lock:
        s = dict(_state)

    lines: list[str] = []

    def gauge(name: str, help_text: str, value: Any, **labels: str) -> None:
        if value is None:
            return
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} gauge")
        lbl = ""
        if labels:
            parts = ",".join(f'{k}="{v}"' for k, v in labels.items() if v is not None)
            if parts:
                lbl = "{" + parts + "}"
        lines.append(f"{name}{lbl} {value}")

    gauge(
        "octopus_electricity_consumption_kwh",
        "Most recent electricity consumption reading in kWh",
        s.get("elec_consumption_kwh"),
        interval_start=s.get("elec_interval_start", ""),
        interval_end=s.get("elec_interval_end", ""),
    )

    gauge(
        "octopus_gas_consumption_m3",
        "Most recent gas consumption reading in cubic metres",
        s.get("gas_consumption_m3"),
        interval_start=s.get("gas_interval_start", ""),
        interval_end=s.get("gas_interval_end", ""),
    )

    gauge(
        "octopus_scrape_success",
        "1 if the last scrape completed without errors",
        s.get("last_scrape_success"),
    )

    gauge(
        "octopus_scrape_duration_seconds",
        "Duration of the last API scrape in seconds",
        s.get("last_scrape_duration"),
    )

    gauge(
        "octopus_scrapes_total",
        "Total number of scrape attempts",
        s.get("scrape_count"),
    )

    gauge(
        "octopus_scrape_errors_total",
        "Total number of scrape errors",
        s.get("error_count"),
    )

    return ("\n".join(lines) + "\n").encode()


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path not in ("/", "/metrics"):
            self.send_response(404)
            self.end_headers()
            return
        body = _render()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: Any) -> None:
        pass


def _poll_loop() -> None:
    while True:
        try:
            _scrape()
        except Exception as e:
            log.error("unexpected scrape error: %s", e)
        time.sleep(SCRAPE_INTERVAL)


if __name__ == "__main__":
    if not API_KEY:
        log.error("OCTOPUS_API_KEY required")
        sys.exit(1)

    if not ELEC_MPAN and not GAS_MPRN:
        log.error("at least one of OCTOPUS_ELECTRICITY_MPAN or OCTOPUS_GAS_MPRN required")
        sys.exit(1)

    log.info("octopus-exporter starting on :%d (interval=%ds)", PORT, SCRAPE_INTERVAL)
    if ELEC_MPAN:
        log.info("electricity: MPAN=%s serial=%s", ELEC_MPAN, ELEC_SERIAL)
    if GAS_MPRN:
        log.info("gas: MPRN=%s serial=%s", GAS_MPRN, GAS_SERIAL)

    _scrape()

    server = HTTPServer(("", PORT), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    _poll_loop()
