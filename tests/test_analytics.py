"""Tests for permanent SQLite analytics rollup and cookie-free site beacon."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3

from gigalean.analytics import (
    classify_ua_family,
    ingest_caddy_logs,
    normalize_endpoint,
    query_analytics_summary,
    record_site_event,
)


def _caddy_line(ts: float, uri: str, ip: str, ua: str, *, method: str = "GET", status: int = 200, country: str = "US") -> str:
    return json.dumps(
        {
            "level": "info",
            "ts": ts,
            "request": {
                "method": method,
                "uri": uri,
                "remote_ip": "104.22.0.1",
                "headers": {
                    "Cf-Connecting-Ip": [ip],
                    "Cf-Ipcountry": [country],
                    "User-Agent": [ua],
                },
            },
            "status": status,
            "size": 512,
            "duration": 0.012,
        }
    )


def test_caddy_ingest_idempotent_rotation_and_multiyear_retention(tmp_path: Path) -> None:
    db = tmp_path / "analytics.db"
    log_file = tmp_path / "access.log"

    now = datetime.now(timezone.utc)
    old_dt = now - timedelta(days=400)  # >1 year ago: must persist forever!
    today_ts = now.timestamp()
    old_ts = old_dt.timestamp()

    lines = [
        _caddy_line(old_ts, "/api/v1/search?q=Noetherian", "198.51.100.10", "curl/8.7.1", country="US"),
        _caddy_line(today_ts, "/api/v1/health?source=install&v=1.1", "203.0.113.42", "curl/8.7.1", country="DE"),
        _caddy_line(today_ts, "/mcp/v1", "203.0.113.42", "Claude-Code/1.0", method="POST", country="DE"),
        _caddy_line(today_ts, "/api/v1/submissions/sub-deadbeef1234", "203.0.113.42", "python-httpx/0.27", country="DE"),
        _caddy_line(today_ts, "/api/v1/search?q=Noetherian", "152.233.47.84", "Gatus/1.0", country="US"),
        _caddy_line(today_ts, "/api/v1/analytics/event", "203.0.113.42", "Mozilla/5.0 Chrome/130.0", method="POST", status=204),
    ]
    log_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    r1 = ingest_caddy_logs(db, log_glob=str(tmp_path / "access.log*"))
    assert r1["lines_ingested"] == 6
    # Re-running with no new lines is a strict no-op (no double counting)
    r2 = ingest_caddy_logs(db, log_glob=str(tmp_path / "access.log*"))
    assert r2["lines_ingested"] == 0

    # Append 1 new line to the same log file -> only 1 line ingested
    with log_file.open("a", encoding="utf-8") as fh:
        fh.write(_caddy_line(today_ts, "/api/v1/stats", "198.51.100.77", "gigalean-cli/1.1", country="GB") + "\n")
    r3 = ingest_caddy_logs(db, log_glob=str(tmp_path / "access.log*"))
    assert r3["lines_ingested"] == 1

    # Record cookie-free site events
    record_site_event(
        db,
        event_type="pageview",
        path="/",
        referrer="https://news.ycombinator.com/item?id=123",
        source="hn",
        client_ip="203.0.113.99",
        user_agent="Mozilla/5.0 Chrome/130.0",
        country="US",
        timestamp_utc=now,
    )
    record_site_event(
        db,
        event_type="pageview",
        path="/",
        referrer="https://gigalean.org/",
        client_ip="203.0.113.99",
        user_agent="Mozilla/5.0 Chrome/130.0",
        country="US",
        timestamp_utc=now,
    )

    # Privacy check: zero raw IPs stored anywhere in analytics.db
    conn = sqlite3.connect(str(db))
    dump_text = "\n".join(conn.iterdump())
    conn.close()
    for ip in ("198.51.100.10", "203.0.113.42", "203.0.113.99", "198.51.100.77", "152.233.47.84"):
        assert ip not in dump_text

    # 30-day window excludes the 400-day-old event; "all" window includes it!
    s30 = query_analytics_summary(db, days=30, include_monitors=False)
    assert s30["totals"]["api_human_requests"] == 4
    assert s30["totals"]["api_monitor_requests"] == 1
    assert s30["totals"]["install_pings"] == 1
    assert s30["totals"]["mcp_requests"] == 1
    assert s30["totals"]["site_pageviews"] == 2
    assert s30["totals"]["site_unique_visitor_days"] == 1
    ep_names = {e["endpoint"] for e in s30["top_endpoints"]}
    assert "/api/v1/submissions/:id" in ep_names
    assert "/api/v1/analytics/event" not in ep_names

    s_all = query_analytics_summary(db, days=None, include_monitors=False)
    assert s_all["totals"]["api_human_requests"] == 5
    assert s_all["window"]["earliest_day"] == old_dt.strftime("%Y-%m-%d")
    assert s_all["window"]["days_with_data"] == 2


def test_analytics_helpers_and_rate_limit_tier() -> None:
    ep, is_inst = normalize_endpoint("/api/v1/health?source=install&v=1.1")
    assert ep == "/api/v1/health"
    assert is_inst is True

    ep2, is_inst2 = normalize_endpoint("/api/v1/profiles/ricfulop/claims")
    assert ep2 == "/api/v1/profiles/:handle/claims"
    assert is_inst2 is False

    assert classify_ua_family("Gatus/1.0") == "Gatus (health monitor)"
    assert classify_ua_family("curl/8.7.1") == "curl"
