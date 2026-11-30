import os
import re
import json
import time
import hashlib
import threading
import requests
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from flask import Flask, render_template, jsonify, request, session
from requests.auth import HTTPBasicAuth
import secrets as _secrets
from database import (
    init_db, SessionLocal, EmployeeSnapshot, MeetingSnapshot, ProjectMapping, SavedReport,
    ingest_merged_bundle, ingest_platform_rows, record_meeting, team_overview,
    compare_periods, COMPARE_METRICS,
    get_criteria, save_criteria, reset_criteria, criteria_schema,
    get_targets, save_targets, targets_schema,predict_performance,
)
from oauth_flow import init_oauth, jira_request, connected_providers, MARKER as OAUTH_MARKER
from dotenv import load_dotenv
load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or _secrets.token_hex(32)
init_db()
# MIGRATION: hardened prod cookies + optional CORS + optional static SPA serving.
# All are no-ops unless the corresponding env var is set.
if os.environ.get("TEAM_PULSE_PROD", "").strip() == "1":
    app.config["SESSION_COOKIE_SECURE"] = True         # HTTPS only
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)

# Optional CORS for a separately-hosted React origin (dev only; prod should be same-origin behind nginx).
_TP_CORS = os.environ.get("TEAM_PULSE_CORS_ORIGIN", "").strip()
if _TP_CORS:
    @app.after_request
    def _migration_cors(resp):
        if request.path.startswith(("/api/", "/oauth/")):
            resp.headers["Access-Control-Allow-Origin"] = _TP_CORS
            resp.headers["Access-Control-Allow-Credentials"] = "true"
            resp.headers["Access-Control-Allow-Headers"] = "Content-Type, X-API-Key"
            resp.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        return resp

# Optional: serve the built SPA from Flask (single-origin deploy). Register LAST.
_SPA_DIST = os.path.join(os.path.dirname(__file__), "frontend", "dist")
if os.path.isdir(_SPA_DIST):
    from flask import send_from_directory

    @app.route("/", defaults={"path": ""})
    @app.route("/<path:path>")
    def _spa(path):
        if path.startswith(("api/", "oauth/")):
            return jsonify({"error": "Not found"}), 404
        if path and os.path.exists(os.path.join(_SPA_DIST, path)):
            return send_from_directory(_SPA_DIST, path)
        return send_from_directory(_SPA_DIST, "index.html")

app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Optional shared API key for /api/* (set TEAM_PULSE_API_KEY env to enforce).
REQUIRED_API_KEY = os.environ.get("TEAM_PULSE_API_KEY", "").strip()

# ==========================================
# TEAM OVERVIEW (database-backed)
# ==========================================
from datetime import date as _date

def _call_view(path, payload, view):
    """Call one of our own endpoints in-process and return its JSON (error dicts included)."""
    with app.test_request_context(path, method="POST", json=payload):
        resp = view()
        return resp.get_json() if hasattr(resp, "get_json") else resp[0].get_json()


def _snapshot_jira(db, data, m, day, days):
    key = m.get("jiraKey")
    if not (key and data.get("jiraToken")):
        return None, "skipped (no Jira key or token)"
    span = days if days else 365          # Jira builds a per-day chart, so All Time is capped at a year
    bundle = _call_view("/api/jira/data", {
        "jiraEmail": data.get("jiraEmail"), "jiraToken": data.get("jiraToken"),
        "jiraDomain": data.get("jiraDomain"), "project": key,
        "start_date": (day - timedelta(days=span)).isoformat(), "end_date": day.isoformat(),
    }, api_jira_data)
    if not bundle or bundle.get("error"):
        raise RuntimeError((bundle or {}).get("error", "no data"))
    rows = []
    for name, s in ((bundle.get("workload") or {}).get("per_employee") or {}).items():
        rows.append({"name": name, "day": day,
                     "tasks": s.get("total", 0), "tasks_done": len(s.get("done", [])),
                     "tasks_in_progress": len(s.get("inprogress", [])),
                     "tasks_blocked": len(s.get("blocked", [])),
                     "tasks_overdue": s.get("overdue", 0),
                     "story_points": float(s.get("story_points", 0) or 0)})
    return ingest_platform_rows(db, "jira", m.get("name", ""), rows), None


def _snapshot_github(db, data, m, day):
    repo = m.get("githubRepo")
    if not (repo and data.get("ghToken")):
        return None, "skipped (no repo or token)"
    # GitHub is always pulled for ALL time and saved under the day each commit/PR really happened,
    # so its history is independent of the Jira/Slack window.
    bundle = _call_view("/api/github/data", {
        "ghToken": data.get("ghToken"), "repo": repo, "paginate": True,
    }, api_github_data)
    if not bundle or bundle.get("error"):
        raise RuntimeError((bundle or {}).get("error", "no data"))
    rows = []
    for login, per_day in (bundle.get("daily") or {}).items():
        for d, c in per_day.items():
            try:
                row_day = datetime.strptime(d, "%Y-%m-%d").date()
            except ValueError:
                continue
            rows.append({"name": login, "day": row_day,
                         "commits": c.get("commits", 0), "prs": c.get("prs", 0),
                         "reviews": c.get("reviews", 0), "issues_resolved": c.get("issues_resolved", 0)})
    return ingest_platform_rows(db, "github", m.get("name", ""), rows), None


def _snapshot_slack(db, data, m, day, days):
    channel = m.get("slackChannel")
    if not (channel and data.get("slackToken")):
        return None, "skipped (no channel or token)"
    payload = {
        "slackToken": data.get("slackToken"), "channel": channel,
        "jiraProject": m.get("jiraKey") or "", "jiraEmail": data.get("jiraEmail"),
        "jiraToken": data.get("jiraToken"), "jiraDomain": data.get("jiraDomain"),
        "mentionThreshold": 2, "workStart": 9, "workEnd": 17,
    }
    if days:                                # no dates = Slack's own "All Time"
        payload["start_date"] = (day - timedelta(days=days)).isoformat()
        payload["end_date"] = day.isoformat()
    bundle = _call_view("/api/slack/data", payload, api_slack_data)
    if not bundle or bundle.get("error"):
        raise RuntimeError((bundle or {}).get("error", "no data"))
    people = {}
    for name, s in (bundle.get("user_stats") or {}).items():
        people[name] = {"name": name, "day": day, "messages": s.get("messages", 0),
                        "blockers_raised": s.get("blockers", 0),
                        "help_requests": s.get("help_requests", 0), "after_hours": 0}
    for a in bundle.get("after_hours_log", []):
        n = a.get("user", "unknown")
        if n in people:
            people[n]["after_hours"] += 1
    return ingest_platform_rows(db, "slack", m.get("name", ""), list(people.values())), None


def _snapshot_clickup(db, data, m, day, days):
    space = str(m.get("clickupSpace") or "").strip()
    token = (data.get("clickupToken") or "").strip()
    if not (space and token):
        return None, "skipped (no ClickUp space or token)"
    bundle = _call_view("/api/clickup/data", {
        "clickupToken": token, "workspace": m.get("clickupWorkspace"), "space": space,
        # Always snapshot ClickUp as a running total (all time), like GitHub is stored independently
        # of the window. A windowed count made every snapshot a different measure, so comparing
        # snapshots (and the Team Overview numbers) looked frozen or random.
        "project": m.get("clickupProject") or "", "days": 0, "force": True,
    }, api_clickup_data)
    if not bundle or bundle.get("error"):
        raise RuntimeError((bundle or {}).get("error", "no data"))
    rows = []
    for mem in bundle.get("members") or []:
        if mem.get("id") == "unassigned" or not mem.get("name"):
            continue
        rows.append({"name": mem.get("name"), "day": day,
                     "tasks": mem.get("created", 0), "tasks_done": mem.get("completed", 0),
                     "tasks_in_progress": mem.get("open_now", 0),
                     "tasks_overdue": mem.get("overdue_now", 0), "tasks_blocked": mem.get("blocked_now", 0)})
    return ingest_platform_rows(db, "clickup", m.get("name", ""), rows), None


@app.route("/api/overview/refresh", methods=["POST"])
def api_overview_refresh():
    """
    Snapshot every platform SEPARATELY. A failure or empty result in one platform never
    affects the others, and each platform keeps its own history.
      body: { days: 0|N (Jira/Slack window; 0 = all time), mappings: [...], <tokens> }
    """
    data = request.json or {}
    days = int(data.get("days") or 0)
    today = _date.today()
    saved = {"jira": 0, "github": 0, "slack": 0, "clickup": 0}
    errors = []
    notes = []

    db = SessionLocal()
    try:
        for m in (data.get("mappings") or []):
            label = m.get("name", "project")
            for pname, fn in (
                ("jira",   lambda: _snapshot_jira(db, data, m, today, days)),
                ("github", lambda: _snapshot_github(db, data, m, today)),
                ("slack",  lambda: _snapshot_slack(db, data, m, today, days)),
                ("clickup", lambda: _snapshot_clickup(db, data, m, today, days)),
            ):
                try:
                    n, note = fn()
                    if note:
                        notes.append(f"{label} · {pname}: {note}")
                    else:
                        saved[pname] += n or 0
                except Exception as e:
                    db.rollback()
                    errors.append(f"{label} · {pname}: {e}")

        # Record upcoming Slack meetings (last 7 days of huddles -> future events not available via API,
        # so we store the most recent ones; they will roll off as time passes).
        slack_token = data.get("slackToken")
        if slack_token:
            try:
                for m in (data.get("recent_meetings") or []):
                    starts = m.get("starts_at")
                    if not starts:
                        continue
                    try:
                        dt = datetime.fromisoformat(starts.replace("Z", "+00:00"))
                    except Exception:
                        continue
                    record_meeting(db, title=m.get("title", "Meeting"), starts_at=dt,
                                   organizer=m.get("organizer", ""),
                                   attendees=int(m.get("attendees") or 0),
                                   channel=m.get("channel", ""))
            except Exception as e:
                errors.append(f"meetings: {e}")

        return jsonify({"saved_rows": sum(saved.values()), "per_platform": saved,
                        "notes": notes, "errors": errors, "date": today.isoformat()})
    finally:
        db.close()


@app.route("/api/overview/clickup-snapshot", methods=["POST"])
def api_overview_clickup_snapshot():
    """
    Save ClickUp on its own (never mixed into Jira/GitHub/Slack).
      body: { clickupToken, workspace, space, days (0 = all time) }
    """
    data = request.json or {}
    token = (data.get("clickupToken") or "").strip()
    space = str(data.get("space") or "").strip()
    if not token or not space:
        return jsonify({"error": "Choose a ClickUp workspace and space in the ClickUp tab first."}), 400
    day = _date.today()
    try:
        bundle = _call_view("/api/clickup/data", {
            "clickupToken": token, "workspace": data.get("workspace"), "space": space,
            "days": int(data.get("days") or 0), "force": True,
        }, api_clickup_data)
        if not bundle or bundle.get("error"):
            return jsonify({"error": (bundle or {}).get("error", "ClickUp returned no data")}), 400
        rows = []
        for m in bundle.get("members") or []:
            if m.get("id") == "unassigned":
                continue
            rows.append({"name": m.get("name"), "day": day,
                         "tasks": m.get("created", 0), "tasks_done": m.get("completed", 0),
                         "tasks_overdue": m.get("overdue_now", 0), "tasks_blocked": m.get("blocked_now", 0)})
        db = SessionLocal()
        try:
            n = ingest_platform_rows(db, "clickup", f"ClickUp space {space}", rows)
        finally:
            db.close()
        return jsonify({"saved_rows": n, "date": day.isoformat()})
    except Exception as e:
        return jsonify({"error": f"ClickUp snapshot failed: {e}"}), 500


@app.route("/api/overview/data", methods=["POST"])
def api_overview_data():
    """Return the full Team Overview payload from the database."""
    data = request.json or {}
    raw_days = data.get("days")
    days = 30 if raw_days is None else int(raw_days)   # 0 = All Time
    db = SessionLocal()
    try:
        return jsonify(team_overview(db, days=days))
    finally:
        db.close()

@app.route("/api/overview/compare", methods=["POST"])
def api_overview_compare():
    """Compare two periods for every person (reads the database only).
      body: { days: 7 | 14 | 30 ... }  -> the last N days against the N days before, OR
            { cur_start, cur_end, prev_start, prev_end }  (YYYY-MM-DD, inclusive) -> any two ranges."""
    data = request.json or {}
    # Filters: employee (person key), project (mapping name), platform, metric
    platform = str(data.get("platform") or "all").strip().lower()
    if platform not in ("jira", "github", "slack", "clickup"):
        platform = None
    flt = {
        "employee": str(data.get("employee") or "").strip() or None,
        "project": str(data.get("project") or "").strip() or None,
        "platform": platform,
        "metric": str(data.get("metric") or "activity").strip() or "activity",
    }
    if flt["metric"] not in COMPARE_METRICS:
        flt["metric"] = "activity"
    keys = ("cur_start", "cur_end", "prev_start", "prev_end")
    given = {k: (data.get(k) or "").strip() for k in keys}
    if any(given.values()):
        if not all(given.values()):
            return jsonify({"error": "Set all four dates (both periods, start and end)."}), 400
        try:
            d = {k: datetime.strptime(v, "%Y-%m-%d").date() for k, v in given.items()}
        except ValueError:
            return jsonify({"error": "Dates must be YYYY-MM-DD."}), 400
        if d["cur_start"] > d["cur_end"] or d["prev_start"] > d["prev_end"]:
            return jsonify({"error": "In each period the start date must be on or before the end date."}), 400
        if d["prev_end"] >= d["cur_start"]:
            return jsonify({"error": "The previous period must end before the current period starts."}), 400
        db = SessionLocal()
        try:
            return jsonify(compare_periods(db, **d, **flt))
        finally:
            db.close()
    # Period presets: weekly / monthly / quarterly (or an explicit number of days)
    preset = {"weekly": 7, "monthly": 30, "quarterly": 90}.get(str(data.get("period") or "").lower())
    try:
        days = preset or int(data.get("days") or 7)
    except (TypeError, ValueError):
        days = 7
    days = max(1, min(days, 365))
    db = SessionLocal()
    try:
        return jsonify(compare_periods(db, days=days, **flt))
    finally:
        db.close()


@app.route("/api/overview/compare-report", methods=["POST"])
def api_overview_compare_report():
    """AI-written report from the comparison facts.
      body: { llmApiKey, scope: "person" | "team", person: {...}, people: [...], meta: {...} }"""
    data = request.json or {}
    api_key = _llm_key(data)
    if not api_key:
        return jsonify({"error": "AI API Key missing."}), 400
    meta = data.get("meta") or {}
    cur, prev = meta.get("current") or {}, meta.get("previous") or {}
    period = (f"this period {cur.get('start')} to {cur.get('end')}, "
              f"previous period {prev.get('start')} to {prev.get('end')}")

    def facts(p):
        lines = [f"- Person: {p.get('name')} | category: {p.get('category')}"
                 f"{' (recovering from low/no activity)' if p.get('recovered') else ''}",
                 f"  {meta.get('metric_label') or 'Activity score'}: previous {p.get('score_previous')} -> current {p.get('score_current')}",
                 f"  Blocked/overdue/blocker items: previous {p.get('issues_previous')} -> current {p.get('issues_current')}"]
        for c in (p.get("changes") or [])[:20]:
            lines.append(f"  {c.get('platform')}: {c.get('label')} {c.get('previous')} -> {c.get('current')}")
        for g in (p.get("gaps") or []):
            lines.append(f"  Gap: {g.get('text')}")
        return "\n".join(lines)

    rules = ("Use only the numbers given. Do not invent causes: phrase possible reasons as questions to ask. "
             "Write Markdown using ### headers and - bullets only (no tables).")
    if data.get("scope") == "team":
        people = (data.get("people") or [])[:40]
        if not people:
            return jsonify({"error": "No people to report on."}), 400
        dropped = [p for p in people if p.get("category") in ("stopped", "declined")]
        improved = [p for p in people if p.get("category") == "improved"]
        prompt = f"""You are an Engineering Director comparing team activity over time ({period}).

PEOPLE WHOSE ACTIVITY DROPPED OR STOPPED
{chr(10).join(facts(p) for p in dropped) or 'None'}

PEOPLE WHO IMPROVED (including those who had little or no work or issues before and now work hard)
{chr(10).join(facts(p) for p in improved) or 'None'}

{rules}
Sections: ### Overview, ### Dropped or Stopped (one short paragraph per person), ### Improved or Recovered (one short paragraph per person), ### Team-level Risks, ### Recommended Actions."""
    else:
        p = data.get("person") or {}
        if not p.get("name"):
            return jsonify({"error": "Missing person."}), 400
        prompt = f"""You are an Engineering Director writing a period-over-period report for one team member ({period}).

{facts(p)}

{rules}
Sections: ### Summary, ### What Changed, ### Issues and Risk Signals, ### Questions to Ask, ### Recommended Actions."""

    text, err = _gemini_text(api_key, prompt)
    if err:
        return jsonify({"error": err}), 500 if err.startswith("Server") else 400
    return jsonify({"report": text})


@app.route("/api/overview/backfill", methods=["POST"])
def api_overview_backfill():
    """
    One-shot: run the merged endpoint for the last N days and write one
    snapshot per day. Slow (N API calls per platform), used only once.
    """
    data = request.json or {}
    days = min(int(data.get("days") or 14), 60)
    mapping = data.get("project") or {}
    if not mapping.get("name"):
        return jsonify({"error": "Missing project mapping."}), 400

    today = _date.today()
    db = SessionLocal()
    written = 0
    try:
        for offset in range(days):
            day = today - timedelta(days=offset)
            payload = {
                "jiraEmail":  data.get("jiraEmail"),
                "jiraToken":  data.get("jiraToken"),
                "jiraDomain": data.get("jiraDomain"),
                "ghToken":    data.get("ghToken"),
                "slackToken": data.get("slackToken"),
                "project":    mapping,
                "start_date": day.isoformat(),
                "end_date":   day.isoformat(),
            }
            try:
                with app.test_request_context("/api/team-pulse/merged", method="POST", json=payload):
                    resp = api_team_pulse_merged()
                    bundle = resp.get_json() if hasattr(resp, "get_json") else resp[0].get_json()
                if bundle and not bundle.get("error"):
                    written += ingest_merged_bundle(db, bundle, day)
            except Exception:
                continue
        return jsonify({"days": days, "rows_written": written})
    finally:
        db.close()

# ==========================================
# SETTINGS: HISTORY STATS + PURGE
# ==========================================
@app.route("/api/settings/history", methods=["GET"])
def api_settings_history():
    from sqlalchemy import func, distinct
    db = SessionLocal()
    try:
        rows = (
            db.query(
                EmployeeSnapshot.platform,
                func.count(EmployeeSnapshot.id).label("rows"),
                func.count(distinct(EmployeeSnapshot.employee_key)).label("people"),
                func.count(distinct(EmployeeSnapshot.snapshot_date)).label("days_saved"),
                func.min(EmployeeSnapshot.snapshot_date).label("first_day"),
                func.max(EmployeeSnapshot.snapshot_date).label("last_day"),
            )
            .group_by(EmployeeSnapshot.platform)
            .all()
        )

        platforms = {}
        for r in rows:
            platforms[r.platform] = {
                "rows": r.rows,
                "people": r.people,
                "days_saved": r.days_saved,
                "first": r.first_day.isoformat() if r.first_day else None,
                "last": r.last_day.isoformat() if r.last_day else None,
            }

        distinct_people = db.query(func.count(distinct(EmployeeSnapshot.employee_key))).scalar() or 0
        all_days = db.query(func.count(distinct(EmployeeSnapshot.snapshot_date))).scalar() or 0

        return jsonify({
            "platforms": platforms,
            "totals": {
                "total_days_tracked": all_days,
                "employees": distinct_people,
                "rows": sum(r.rows for r in rows),
            },
        })
    finally:
        db.close()

@app.route("/api/settings/db/tables", methods=["GET"])
def api_db_tables():
    """Read-only: every table in the database with its row count and column count."""
    from sqlalchemy import inspect, text
    from database import engine
    insp = inspect(engine)
    out = []
    with engine.connect() as conn:
        for t in sorted(insp.get_table_names()):
            n = conn.execute(text(f'SELECT COUNT(*) FROM "{t}"')).scalar() or 0
            out.append({"name": t, "rows": n, "columns": len(insp.get_columns(t))})
    return jsonify({"tables": out})


# Secrets are never sent to the browser: columns like access_token / client_secret show as bullets.
_DB_SECRET = re.compile(r"(token|secret|password|passwd|api_?key|credential)", re.I)
_DB_HIDDEN = "\u2022\u2022\u2022\u2022\u2022\u2022\u2022\u2022"
_DB_CELL_CAP = 50000          # per cell in the grid; Export CSV has no cap


def _db_redact_json(txt):
    try:
        obj = json.loads(txt)
    except Exception:
        return txt

    def walk(o):
        if isinstance(o, dict):
            return {k: (_DB_HIDDEN if _DB_SECRET.search(str(k)) and v else walk(v)) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x) for x in o]
        return o
    return json.dumps(walk(obj), ensure_ascii=False)


def _db_row(table, cols, raw):
    """One row as display strings, with secrets hidden."""
    vals = ["" if v is None else str(v) for v in raw]
    row_key = vals[cols.index("key")] if table == "app_settings" and "key" in cols else ""
    for i, c in enumerate(cols):
        if not vals[i]:
            continue
        if _DB_SECRET.search(c) or (table == "app_settings" and c == "value" and _DB_SECRET.search(row_key)):
            vals[i] = _DB_HIDDEN
        elif c in ("extra", "value") and vals[i][:1] in "{[":
            vals[i] = _db_redact_json(vals[i])
    return vals


def _db_table_or_none(table):
    from sqlalchemy import inspect
    from database import engine
    insp = inspect(engine)
    if table not in insp.get_table_names():           # whitelist: never build SQL from raw input
        return None, None
    return insp, [c["name"] for c in insp.get_columns(table)]


@app.route("/api/settings/db/rows", methods=["POST"])
def api_db_rows():
    """Read-only: one page of rows. body: { table, limit<=1000, offset, search?, order: desc|asc }"""
    from sqlalchemy import text
    from database import engine
    data = request.json or {}
    table = str(data.get("table") or "")
    insp, cols = _db_table_or_none(table)
    if insp is None:
        return jsonify({"error": "Unknown table."}), 400
    try:
        limit = max(1, min(int(data.get("limit") or 100), 1000))
        offset = max(0, int(data.get("offset") or 0))
    except (TypeError, ValueError):
        return jsonify({"error": "limit and offset must be numbers."}), 400
    direction = "ASC" if str(data.get("order")).lower() == "asc" else "DESC"
    order = f'ORDER BY "id" {direction}' if "id" in cols else ""

    params = {"l": limit, "o": offset}
    where = ""
    q = str(data.get("search") or "").strip().lower()
    if q:
        searchable = [c for c in cols if not _DB_SECRET.search(c)]    # never search hidden columns
        if searchable:
            where = "WHERE " + " OR ".join(f'LOWER(CAST("{c}" AS TEXT)) LIKE :s' for c in searchable)
            params["s"] = f"%{q}%"

    with engine.connect() as conn:
        count_sql = f'SELECT COUNT(*) FROM "{table}" {where}'
        total = conn.execute(text(count_sql), {k: v for k, v in params.items() if k == "s"}).scalar() or 0
        res = conn.execute(text(f'SELECT * FROM "{table}" {where} {order} LIMIT :l OFFSET :o'), params)
        rows = []
        for r in res.fetchall():
            row = _db_row(table, cols, r)
            rows.append([v if len(v) <= _DB_CELL_CAP else v[:_DB_CELL_CAP] + f"\u2026 [{len(v)} chars - use Export CSV for the full value]"
                         for v in row])
    return jsonify({"table": table, "columns": cols, "rows": rows, "total": total, "limit": limit,
                    "offset": offset, "hidden_columns": [c for c in cols if _DB_SECRET.search(c)]})


def _db_write_csv(conn, table, cols, write):
    """Stream every row of a table as CSV through write(str)."""
    import csv, io
    from sqlalchemy import text
    order = 'ORDER BY "id" ASC' if "id" in cols else ""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    res = conn.execute(text(f'SELECT * FROM "{table}" {order}'))
    while True:
        chunk = res.fetchmany(1000)
        if not chunk:
            break
        for r in chunk:
            w.writerow(_db_row(table, cols, r))
        write(buf.getvalue()); buf.seek(0); buf.truncate(0)
    write(buf.getvalue())


@app.route("/api/settings/db/export", methods=["GET"])
def api_db_export():
    """Download one whole table as CSV (secrets hidden, nothing truncated)."""
    from flask import Response, stream_with_context
    from database import engine
    table = str(request.args.get("table") or "")
    insp, cols = _db_table_or_none(table)
    if insp is None:
        return jsonify({"error": "Unknown table."}), 400

    def gen():
        parts = []
        with engine.connect() as conn:
            _db_write_csv(conn, table, cols, parts.append)
        yield "\ufeff"
        yield from parts
    return Response(stream_with_context(gen()), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})


@app.route("/api/settings/db/export-all", methods=["GET"])
def api_db_export_all():
    """Download the whole database as a ZIP with one CSV per table."""
    import io, zipfile
    from flask import send_file
    from sqlalchemy import inspect
    from database import engine
    insp = inspect(engine)
    mem = io.BytesIO()
    with zipfile.ZipFile(mem, "w", zipfile.ZIP_DEFLATED) as zf, engine.connect() as conn:
        for t in sorted(insp.get_table_names()):
            cols = [c["name"] for c in insp.get_columns(t)]
            with zf.open(f"{t}.csv", "w") as f:
                f.write(b"\xef\xbb\xbf")
                _db_write_csv(conn, t, cols, lambda chunk, f=f: f.write(chunk.encode("utf-8")))
    mem.seek(0)
    return send_file(mem, mimetype="application/zip", as_attachment=True, download_name="team-pulse-database.zip")


@app.route("/api/settings/history/purge", methods=["POST"])
def api_settings_history_purge():
    """
    Delete snapshot history. Body:
      { "platform": "jira" | "github" | "slack" | "clickup" | "all",
        "before":   "YYYY-MM-DD" (optional; keep rows on/after this date) }
    Returns the number of rows removed.
    """
    data = request.json or {}
    platform = (data.get("platform") or "all").lower()
    before = data.get("before")

    db = SessionLocal()
    try:
        q = db.query(EmployeeSnapshot)
        if platform != "all":
            q = q.filter(EmployeeSnapshot.platform == platform)
        if before:
            try:
                cutoff = datetime.strptime(before, "%Y-%m-%d").date()
                q = q.filter(EmployeeSnapshot.snapshot_date < cutoff)
            except ValueError:
                return jsonify({"error": "before must be YYYY-MM-DD"}), 400

        removed = q.delete(synchronize_session=False)

        if platform == "all" and not before:
            removed_meetings = db.query(MeetingSnapshot).delete(synchronize_session=False)
        else:
            removed_meetings = 0

        db.commit()
        return jsonify({
            "removed_rows": removed,
            "removed_meetings": removed_meetings,
            "platform": platform,
            "before": before,
        })
    finally:
        db.close()

@app.route("/api/settings/criteria", methods=["GET"])
def api_get_criteria():
    """Per-platform manual criteria (Jira, GitHub, Slack, ClickUp) plus the rule list for the UI."""
    db = SessionLocal()
    try:
        return jsonify({"criteria": get_criteria(db), "schema": criteria_schema()})
    finally:
        db.close()


@app.route("/api/settings/criteria", methods=["POST"])
def api_save_criteria():
    data = request.json or {}
    db = SessionLocal()
    try:
        try:
            saved = save_criteria(db, data.get("criteria") or {})
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"criteria": saved, "schema": criteria_schema()})
    finally:
        db.close()


@app.route("/api/settings/criteria/reset", methods=["POST"])
def api_reset_criteria():
    db = SessionLocal()
    try:
        return jsonify({"criteria": reset_criteria(db), "schema": criteria_schema()})
    finally:
        db.close()


@app.route("/api/settings/targets", methods=["GET"])
def api_get_targets():
    """User-defined targets (variable + target value + frequency) and suggestions for the UI."""
    db = SessionLocal()
    try:
        return jsonify({"targets": get_targets(db), "schema": targets_schema()})
    finally:
        db.close()


@app.route("/api/settings/targets", methods=["POST"])
def api_save_targets():
    data = request.json or {}
    db = SessionLocal()
    try:
        try:
            saved = save_targets(db, data.get("targets") or [])
        except ValueError as e:
            return jsonify({"error": str(e)}), 400
        return jsonify({"targets": saved, "schema": targets_schema()})
    finally:
        db.close()


@app.errorhandler(Exception)
def _json_errors(e):
    """Never send an HTML error page to the dashboard: /api/* always answers in JSON."""
    from werkzeug.exceptions import HTTPException
    if not (request.path.startswith("/api/") or
            (request.path.startswith("/oauth/") and request.method == "POST")):
        if isinstance(e, HTTPException):
            return e
        raise e
    if isinstance(e, HTTPException):
        return jsonify({"error": f"{e.code} {e.name}: {e.description}"}), e.code
    app.logger.exception("Unhandled error on %s", request.path)
    return jsonify({"error": f"Server error on {request.path}: {type(e).__name__}: {e}"}), 500

@app.route("/healthz", methods=["GET"])
def healthz():
    """Railway / uptime health check: proves the app is up and the database answers."""
    from sqlalchemy import text
    from database import engine
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return jsonify({"ok": True, "database": engine.dialect.name})
    except Exception as e:
        return jsonify({"ok": False, "database": engine.dialect.name, "error": type(e).__name__}), 503


@app.route("/api/auth/check", methods=["GET"])
def api_auth_check():
    return jsonify({"authenticated": bool(session.get("authenticated"))})

@app.before_request
def _gate_api():
    if not request.path.startswith("/api/"):
        return None

    if request.endpoint in ("api_session_init", "api_logout", "api_test_connections",
                            "api_admin_login", "api_auth_check"):
        return None

    api_key = (request.headers.get("X-API-Key") or "").strip()
    if REQUIRED_API_KEY:
        if api_key == REQUIRED_API_KEY or session.get("authenticated"):
            return None
        return jsonify({"error": "Unauthorized. Provide X-API-Key or complete setup."}), 401
    if session.get("authenticated"):
        return None
    body = request.get_json(silent=True) or {}
    if any(body.get(k) for k in ("jiraToken", "ghToken", "slackToken", "llmApiKey", "clickupToken")):
        return None
    return jsonify({"error": "Unauthorized. Complete workspace setup first."}), 401


# ==========================================
# AI REPORTS: generate a report for any page + save it to the AI Reports library
# ==========================================
_REPORT_LABELS = {"overview": "Overview", "unified": "Unified View", "jira": "Jira", "github": "GitHub",
                  "slack": "Slack", "clickup": "ClickUp", "compare": "Compare Periods"}
_REPORT_PLATFORMS = ("jira", "github", "slack", "clickup")


def _report_context(db, page, days):
    """Data the AI writes from, taken from the saved snapshots (the same data Overview/Compare use)."""
    if page == "compare":
        cmp_ = compare_periods(db, days=days or 7)
        if not cmp_.get("has_data"):
            return None

        def brief(lst):
            return [{"name": p["name"], "previous": p["score_previous"], "current": p["score_current"],
                     "change": p["delta"], "summary": p["headline"]} for p in lst[:25]]
        return {"current_period": cmp_["meta"]["current"], "previous_period": cmp_["meta"]["previous"],
                "metric": cmp_["meta"]["metric_label"], "dropped": brief(cmp_["dropped"]),
                "improved": brief(cmp_["improved"]), "steady": brief(cmp_["steady"])}

    ov = team_overview(db, days)
    if not ov.get("has_data"):
        return None
    if page in _REPORT_PLATFORMS:
        blk = dict(ov["platforms"][page])
        if not blk.get("has_data"):
            return None
        blk["people"] = blk.get("people", [])[:25]
        return {"range": ov["range"], "platform": page, **blk}
    platforms = {p: {"has_data": b["has_data"], "totals": b["totals"], "change": b["change"],
                     "compare_label": b["compare_label"]} for p, b in ov["platforms"].items()}
    keep = ("name", "label", "risk", "platforms", "jira_done", "clickup_done", "commits", "messages")
    return {"range": ov["range"], "totals": ov["totals"], "platform_contribution": ov["platform_contribution"],
            "platforms": platforms, "weekly": ov["weekly"],
            "employees": [{k: e[k] for k in keep if k in e} for e in ov["employees"][:30]]}


@app.route("/api/reports/generate", methods=["POST"])
def api_reports_generate():
    """body: { llmApiKey, page, days (0 = all time), context? }  -> { report, title, subtitle, prediction }
    Without `context` the data comes from the saved snapshots for that page."""
    data = request.json or {}
    api_key = _llm_key(data)
    if not api_key:
        return jsonify({"error": "AI API Key missing."}), 400
    page = str(data.get("page") or "overview").strip().lower()
    label = _REPORT_LABELS.get(page, page.replace("-", " ").title())
    try:
        days = max(0, int(data.get("days") if data.get("days") is not None else 30))
    except (TypeError, ValueError):
        days = 30

    ctx = data.get("context")
    live = ctx not in (None, "", {}, [])      # the page sent the data it is showing
    if not live:
        db = SessionLocal()
        try:
            ctx = _report_context(db, page, days)
        finally:
            db.close()
    if not ctx:
        return jsonify({"error": "No saved data for this page yet. Open Overview, click Refresh to save a "
                                 "snapshot, then try again."}), 400

    period = "all recorded time" if not days else f"the last {days} days"
    covers = "the timeframe given in the data" if live else period
    shown = "live page data" if live else period

    # ---- Prediction from the admin's criteria (never allowed to break the report) ----
    db = SessionLocal()
    try:
        pred = predict_performance(db, days, platforms=[page] if page in _REPORT_PLATFORMS else None)
    except Exception as e:
        print(f"[predict] failed: {type(e).__name__}: {e}")
        pred = {"enabled": False, "people": [], "platforms": [], "horizon_days": days or 30,
                "summary": {"High Performer": 0, "On Track": 0, "At Risk": 0, "total": 0},
                "note": "Prediction failed; see server log."}
    finally:
        db.close()

    if pred["enabled"] and pred["people"]:
        pred_json = json.dumps({"horizon_days": pred["horizon_days"], "summary": pred["summary"],
                                "people": pred["people"][:25]}, default=str)[:12000]
        pred_block = f"""
PREDICTIONS (computed by the system from trends and the admin's criteria; treat as the forecast, do not recompute)
{pred_json}
"""
        pred_section = (f"### Predicted Performance   (next {pred['horizon_days']} days: who is likely to pass or "
                        "fail the criteria, with projected vs required numbers, and the confidence level)\n")
        pred_rule = ("Predictions are trend estimates, not certainties: say so, and mention low-confidence "
                     "cases (few data points) explicitly. ")
    else:
        pred_block, pred_section, pred_rule = "", "", ""

    prompt = f"""You are an Engineering Director writing a clear, professional report for the "{label}" section of a team analytics dashboard, covering {covers}.

Use ONLY the JSON data below. If something is missing, say so; never invent numbers or names. {pred_rule}
Write in Markdown with exactly these sections:
### Executive Summary   (2-3 sentences)
### Key Metrics         (bullets that quote the real numbers)
### Highlights          (what is going well, with names where the data supports it)
### Risks and Concerns  (what needs attention, with names where the data supports it)
{pred_section}### Recommended Actions (numbered, specific, practical; base them on the predictions when present)
Keep it concise. No preamble, no closing remarks, no code fences.

DATA:
{json.dumps(ctx, default=str)[:24000]}
{pred_block}"""
    text, err = _gemini_text(api_key, prompt)
    if err:
        return jsonify({"error": err}), 500 if err.startswith("Server") else 400
    return jsonify({"report": text, "title": f"{label} Report",
                    "subtitle": f"{label} | {shown} | AI-generated {datetime.utcnow().strftime('%d %b %Y')}",
                    "prediction": pred})

def _saved_report_row(r):
    return {"id": r.id, "title": r.title, "source": r.source or "", "subtitle": r.subtitle or "",
            "badge": r.badge or "", "created_at": r.created_at.isoformat() + "Z" if r.created_at else None}


@app.route("/api/reports", methods=["GET"])
def api_list_reports():
    db = SessionLocal()
    try:
        rows = db.query(SavedReport).order_by(SavedReport.created_at.desc()).limit(300).all()
        return jsonify({"reports": [_saved_report_row(r) for r in rows]})
    finally:
        db.close()


@app.route("/api/reports", methods=["POST"])
def api_save_report():
    data = request.json or {}
    title = (data.get("title") or "").strip()[:300]
    md = data.get("md") or ""
    if not title or not md.strip():
        return jsonify({"error": "A report needs a title and content."}), 400
    if len(md) > 200000:
        return jsonify({"error": "Report is too large to save."}), 400
    checks = data.get("checks")
    db = SessionLocal()
    try:
        row = SavedReport(title=title, source=str(data.get("source") or "")[:50],
                          subtitle=str(data.get("subtitle") or "")[:500],
                          badge=str(data.get("badge") or "")[:60], body_md=md,
                          checks_json=json.dumps(checks) if isinstance(checks, list) and checks else "")
        db.add(row)
        db.commit()
        return jsonify(_saved_report_row(row))
    finally:
        db.close()


@app.route("/api/reports/get", methods=["POST"])
def api_get_report():
    data = request.json or {}
    db = SessionLocal()
    try:
        row = db.query(SavedReport).filter_by(id=int(data.get("id") or 0)).one_or_none()
        if not row:
            return jsonify({"error": "Report not found."}), 404
        out = _saved_report_row(row)
        out["md"] = row.body_md
        try:
            out["checks"] = json.loads(row.checks_json) if row.checks_json else []
        except ValueError:
            out["checks"] = []
        return jsonify({"report": out})
    finally:
        db.close()


@app.route("/api/reports/delete", methods=["POST"])
def api_delete_report():
    data = request.json or {}
    db = SessionLocal()
    try:
        n = db.query(SavedReport).filter_by(id=int(data.get("id") or 0)).delete(synchronize_session=False)
        db.commit()
        if not n:
            return jsonify({"error": "Report not found."}), 404
        return jsonify({"deleted": int(data["id"])})
    finally:
        db.close()


# ==========================================
# PROJECT MAPPINGS
# ==========================================
def _mapping_to_dict(r):
    return {
        "id": r.id,
        "name": r.name,
        "jiraKey": r.jira_key or "",
        "githubRepo": r.github_repo or "",
        "slackChannel": r.slack_channel or "",
        "clickupWorkspace": r.clickup_workspace or "",
        "clickupSpace": r.clickup_space or "",
        "clickupProject": r.clickup_project or "",
    }


@app.route("/api/mappings", methods=["GET"])
def api_list_mappings():
    db = SessionLocal()
    try:
        rows = db.query(ProjectMapping).order_by(ProjectMapping.name).all()
        return jsonify({"mappings": [_mapping_to_dict(r) for r in rows]})
    finally:
        db.close()


@app.route("/api/mappings", methods=["POST"])
def api_save_mapping():
    """Create a mapping, or update it when `id` is sent."""
    data = request.json or {}
    name = (data.get("name") or "").strip()
    if not name:
        return jsonify({"error": "Project name is required."}), 400

    fields = {
        "jira_key": (data.get("jiraKey") or "").strip(),
        "github_repo": (data.get("githubRepo") or "").strip(),
        "slack_channel": (data.get("slackChannel") or "").strip(),
        "clickup_workspace": str(data.get("clickupWorkspace") or "").strip(),
        "clickup_space": str(data.get("clickupSpace") or "").strip(),
        "clickup_project": str(data.get("clickupProject") or "").strip(),
    }
    if not any(fields.values()):
        return jsonify({"error": "Link at least one platform (Jira, GitHub, Slack or ClickUp)."}), 400

    db = SessionLocal()
    try:
        row = None
        if data.get("id"):
            row = db.query(ProjectMapping).filter_by(id=int(data["id"])).one_or_none()
        clash = db.query(ProjectMapping).filter(ProjectMapping.name == name)
        if row is not None:
            clash = clash.filter(ProjectMapping.id != row.id)
        if clash.first():
            return jsonify({"error": f'A mapping named "{name}" already exists.'}), 409
        if row is None:
            row = ProjectMapping(name=name)
            db.add(row)
        row.name = name
        for k, v in fields.items():
            setattr(row, k, v)
        db.commit()
        return jsonify({"mapping": _mapping_to_dict(row)})
    finally:
        db.close()


@app.route("/api/mappings/delete", methods=["POST"])
def api_delete_mapping():
    data = request.json or {}
    try:
        mid = int(data.get("id"))
    except (TypeError, ValueError):
        return jsonify({"error": "Missing mapping id."}), 400
    db = SessionLocal()
    try:
        n = db.query(ProjectMapping).filter_by(id=mid).delete(synchronize_session=False)
        db.commit()
        if not n:
            return jsonify({"error": "Mapping not found."}), 404
        return jsonify({"deleted": mid})
    finally:
        db.close()


# ==========================================
# ADMIN AUTHENTICATION
# ==========================================
@app.route("/api/admin/login", methods=["POST"])
def api_admin_login():
    data = request.json or {}
    admin_id = data.get("adminId", "").strip()
    password = data.get("password", "").strip()

    # Secure credential check
    if admin_id == "Olyss39917" and password == "Olyss.ali.786":
        session["authenticated"] = True
        return jsonify({"success": True})

    return jsonify({"error": "Invalid Admin ID or Password"}), 401

@app.route("/api/session/init", methods=["POST"])
def api_session_init():
    """Establish a session after successful setup / credential check."""
    data = request.json or {}
    if not any(data.get(k) for k in ("jiraToken", "ghToken", "slackToken", "llmApiKey", "clickupToken")):
        return jsonify({"error": "No credentials provided"}), 400
    # The OAuth placeholder is only valid for providers that are really connected, and when a shared
    # API key is configured the caller must present it (stored tokens belong to the server owner).
    marker_keys = {"jiraToken": "jira", "ghToken": "github", "slackToken": "slack", "clickupToken": "clickup"}
    wanted = {p for k, p in marker_keys.items() if data.get(k) == OAUTH_MARKER}
    if wanted:
        if REQUIRED_API_KEY and (request.headers.get("X-API-Key") or "").strip() != REQUIRED_API_KEY \
                and not session.get("authenticated"):
            return jsonify({"error": "Unauthorized. Provide X-API-Key."}), 401
        missing = wanted - connected_providers()
        if missing:
            return jsonify({"error": "Not connected: " + ", ".join(sorted(missing)) + ". Use the Connect buttons."}), 400
    session["authenticated"] = True
    return jsonify({"success": True})



# ==========================================
# HELPERS
# ==========================================
def _clean_domain(domain: str) -> str:
    """Normalize a Jira domain: strip scheme, trailing slashes, spaces."""
    if not domain:
        return ""
    d = domain.strip()
    d = d.replace("https://", "").replace("http://", "")
    return d.strip("/").strip()


def _normalize_name(name: str) -> str:
    """Normalize a name for fuzzy matching across platforms."""
    if not name:
        return ""
    s = str(name).lower().strip()
    s = s.split("@")[0]
    s = re.sub(r"[._\-]", " ", s)
    s = re.sub(r"[^a-z0-9 ]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _names_similar(a: str, b: str) -> bool:
    """Heuristic match: same normalized name, first-token match, or all tokens overlap."""
    if not a or not b:
        return False
    na, nb = _normalize_name(a), _normalize_name(b)
    if na == nb:
        return True
    ta = [t for t in na.split(" ") if t]
    tb = [t for t in nb.split(" ") if t]
    if ta and tb:
        smallest = min(len(ta), len(tb))
        overlap = sum(1 for x in ta if x in tb)
        if overlap >= smallest:
            return True
        if ta[0] == tb[0]:
            return True
    return False


# ==========================================
# GITHUB INTEGRATION
# ==========================================
@app.route("/api/github/repos", methods=["POST"])
def api_github_repos():
    data = request.json or {}
    token, user = data.get("ghToken"), data.get("ghUser")
    if not token:
        return jsonify({"error": "Missing GitHub Token"}), 400
    headers = {"Authorization": f"Bearer {token}"}
    try:
        if user:
            repos_url = f"https://api.github.com/users/{user}/repos?per_page=100&sort=updated"
        else:   # OAuth connection: no username needed, list what the signed-in account can access
            repos_url = ("https://api.github.com/user/repos?per_page=100&sort=updated"
                         "&affiliation=owner,collaborator,organization_member")
        res = requests.get(repos_url, headers=headers, timeout=15)
        if res.status_code != 200:
            return jsonify({"error": f"GitHub Auth Failed ({res.status_code}): {res.text[:200]}"}), 401
        return jsonify({"repos": [r["full_name"] for r in res.json()]})
    except Exception as e:
        return jsonify({"error": f"GitHub request failed: {e}"}), 500


@app.route("/api/github/data", methods=["POST"])
def api_github_data():
    data = request.json or {}
    token, repo = data.get("ghToken"), data.get("repo")
    start_date, end_date = data.get("start_date"), data.get("end_date")
    if not token or not repo:
        return jsonify({"error": "Missing GitHub token or repo"}), 400
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}

    def _gh_get(url):
        r = requests.get(url, headers=headers, timeout=20)
        if r.status_code == 401:
            raise PermissionError("GitHub auth failed (401)")
        if r.status_code == 403:
            raise PermissionError(f"GitHub rate limit or forbidden (403): {r.text[:150]}")
        if r.status_code >= 400:
            raise RuntimeError(f"GitHub {r.status_code}: {r.text[:200]}")
        return r.json()

    try:
        commits_url = f"https://api.github.com/repos/{repo}/commits?per_page=100"
        if start_date:
            commits_url += f"&since={start_date}T00:00:00Z"
        if end_date:
            commits_url += f"&until={end_date}T23:59:59Z"
        # Snapshots pass paginate=True so older history isn't cut off at the first 100 commits.
        commits = []
        for page in range(1, (5 if data.get("paginate") else 1) + 1):
            batch = _gh_get(f"{commits_url}&page={page}")
            if not isinstance(batch, list) or not batch:
                break
            commits.extend(batch)
            if len(batch) < 100:
                break
        prs = _gh_get(f"https://api.github.com/repos/{repo}/pulls?state=all&per_page=100&sort=updated&direction=desc")
        issues = _gh_get(f"https://api.github.com/repos/{repo}/issues?state=all&per_page=100")
    except PermissionError as e:
        return jsonify({"error": str(e)}), 401
    except Exception as e:
        return jsonify({"error": f"GitHub request failed: {e}"}), 500

    commits = commits if isinstance(commits, list) else []
    prs = prs if isinstance(prs, list) else []
    issues = issues if isinstance(issues, list) else []

    start_dt = datetime.strptime(start_date, "%Y-%m-%d") if start_date else datetime.now() - timedelta(days=7)
    end_dt = datetime.strptime(end_date, "%Y-%m-%d") if end_date else datetime.now()
    delta_days = max((end_dt - start_dt).days, 1)

    weeks = max(delta_days // 7, 1)
    weeks_array = [f"Week {i + 1}" for i in range(weeks)]
    commits_per_week = [0] * weeks

    contributors = {}
    recent_activity = []
    daily = {}   # {login: {"YYYY-MM-DD": {"commits": n, "prs": n, "reviews": n, "issues_resolved": n}}}

    def _bump(login, day, key):
        if login and day:
            daily.setdefault(login, {}).setdefault(day, {})
            daily[login][day][key] = daily[login][day].get(key, 0) + 1

    def get_contributor(username, avatar):
        if username not in contributors:
            contributors[username] = {
                "User": username, "Avatar": avatar, "Commits": 0, "PRs": 0, "Reviews": 0,
                "IssuesResolved": 0, "LinesAdded": 0, "LinesDeleted": 0,
                "PRTurnaroundDays": 0, "PRCount": 0,
            }
        return contributors[username]

    loc_sampled = 0
    LOC_SAMPLE_LIMIT = 15

    for c in commits:
        if not c.get("author") or not c.get("commit"):
            continue
        try:
            commit_dt = datetime.strptime(c["commit"]["author"]["date"][:10], "%Y-%m-%d")
        except Exception:
            continue
        if commit_dt > end_dt:
            continue
        u = c["author"]["login"]
        msg = c["commit"]["message"].split("\n")[0][:80]
        con = get_contributor(u, c["author"]["avatar_url"])
        con["Commits"] += 1
        _bump(u, commit_dt.strftime("%Y-%m-%d"), "commits")
        week_idx = min((commit_dt - start_dt).days // 7, weeks - 1)
        if week_idx >= 0:
            commits_per_week[week_idx] += 1

        try:
            ts = datetime.strptime(c["commit"]["author"]["date"][:19], "%Y-%m-%dT%H:%M:%S").timestamp()
        except Exception:
            ts = commit_dt.timestamp()
        recent_activity.append({
            "user": u, "ts": ts, "type": "commit",
            "text": msg, "sha": (c.get("sha") or "")[:7],
        })

        if loc_sampled < LOC_SAMPLE_LIMIT and c.get("sha"):
            try:
                detail = _gh_get(f"https://api.github.com/repos/{repo}/commits/{c['sha']}")
                stats = detail.get("stats") or {}
                con["LinesAdded"] += int(stats.get("additions") or 0)
                con["LinesDeleted"] += int(stats.get("deletions") or 0)
                loc_sampled += 1
            except Exception:
                pass

    REVIEW_LIMIT = 20
    for idx, pr in enumerate(prs):
        if not pr.get("user"):
            continue
        try:
            created_dt = datetime.strptime(pr["created_at"][:10], "%Y-%m-%d")
            end_pr_dt = datetime.strptime(
                (pr.get("merged_at") or pr.get("closed_at") or pr["created_at"])[:10], "%Y-%m-%d"
            )
        except Exception:
            continue
        days_open = max((end_pr_dt - created_dt).days, 0)
        con = get_contributor(pr["user"]["login"], pr["user"]["avatar_url"])
        con["PRs"] += 1
        _bump(pr["user"]["login"], pr["created_at"][:10], "prs")
        con["PRTurnaroundDays"] += days_open
        con["PRCount"] += 1

        try:
            pr_ts = datetime.strptime(pr["created_at"][:19], "%Y-%m-%dT%H:%M:%S").timestamp()
        except Exception:
            pr_ts = created_dt.timestamp()
        state = "merged" if pr.get("merged_at") else pr.get("state", "open")
        recent_activity.append({
            "user": pr["user"]["login"], "ts": pr_ts, "type": "pr",
            "text": f"PR #{pr.get('number')} {state}: {(pr.get('title') or '')[:80]}",
            "number": pr.get("number"),
        })

        if idx < REVIEW_LIMIT:
            try:
                reviews_res = requests.get(
                    f"https://api.github.com/repos/{repo}/pulls/{pr['number']}/reviews",
                    headers=headers, timeout=15,
                )
                if reviews_res.status_code == 200:
                    for rev in reviews_res.json():
                        if rev.get("user"):
                            rev_con = get_contributor(
                                rev["user"]["login"], rev["user"].get("avatar_url")
                            )
                            rev_con["Reviews"] += 1
                            _bump(rev["user"]["login"], (rev.get("submitted_at") or "")[:10], "reviews")
            except Exception:
                pass

    for i in issues:
        if not i.get("user") or "pull_request" in i or i.get("state") != "closed":
            continue
        issue_date = (i.get("closed_at") or i.get("created_at") or "")[:10]
        if start_date and issue_date and issue_date < start_date:
            continue
        if end_date and issue_date and issue_date > end_date:
            continue
        con = get_contributor(i["user"]["login"], i["user"].get("avatar_url"))
        con["IssuesResolved"] += 1
        _bump(i["user"]["login"], issue_date, "issues_resolved")

    for u in contributors:
        if contributors[u]["PRCount"] > 0:
            contributors[u]["PRTurnaroundDays"] = round(
                contributors[u]["PRTurnaroundDays"] / contributors[u]["PRCount"], 1
            )

    recent_activity.sort(key=lambda x: x["ts"], reverse=True)

    return jsonify({
        "weeks_array": weeks_array,
        "commits_per_week": commits_per_week,
        "contributors": sorted(contributors.values(), key=lambda x: x["Commits"], reverse=True),
        "recent_activity": recent_activity[:200],
        "loc_sampled": loc_sampled,
        "daily": daily,
    })


# ==========================================
# JIRA INTEGRATION
# ==========================================
@app.route("/api/jira/projects", methods=["POST"])
def api_jira_projects():
    data = request.json or {}
    email = (data.get("jiraEmail") or "").strip()
    token = (data.get("jiraToken") or "").strip()
    domain = _clean_domain(data.get("jiraDomain") or "")

    if not email or not token or not domain:
        return jsonify({"error": "Missing Jira credentials (email / token / domain)"}), 400

    try:
        res = jira_request("GET", domain, "/rest/api/2/project", email, token, timeout=15)
        if res.status_code == 401:
            return jsonify({"error": "Jira auth failed (401). Check email + API token."}), 401
        if res.status_code == 403:
            return jsonify({"error": "Jira forbidden (403). Token may lack scope read:project:jira."}), 403
        if res.status_code != 200:
            return jsonify({"error": f"Jira returned {res.status_code}: {res.text[:200]}"}), 400
        return jsonify({
            "projects": [{"key": p["key"], "name": p["name"]} for p in res.json()]
        })
    except requests.exceptions.RequestException as e:
        return jsonify({"error": f"Network error contacting Jira: {e}"}), 500
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/jira/data", methods=["POST"])
def api_jira_data():
    data = request.json or {}
    email = data.get("jiraEmail")
    token = data.get("jiraToken")
    domain = _clean_domain(data.get("jiraDomain"))
    project = data.get("project")
    start_date, end_date = data.get("start_date"), data.get("end_date")

    if not all([email, token, domain, project]):
        return jsonify({"error": "Missing Jira credentials or project"}), 400

    if start_date and end_date:
        start_dt = datetime.strptime(start_date, '%Y-%m-%d')
        end_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59, second=59)
    else:
        start_dt = datetime.now() - timedelta(days=30)
        end_dt = datetime.now()

    jql = f"project = '{project}' ORDER BY updated DESC"
    fields = ["summary", "status", "statusCategory", "assignee", "reporter",
              "customfield_10016", "issuetype", "created", "updated",
              "resolutiondate", "duedate", "priority", "labels",
              "timeoriginalestimate", "timeestimate", "timespent",
              "aggregatetimespent", "project", "sprint", "parent"]

    issues = []
    next_page_token = None

    try:
        while True:
            payload = {"jql": jql, "maxResults": 100, "fields": fields}
            if next_page_token:
                payload["nextPageToken"] = next_page_token

            res = jira_request("POST", domain, "/rest/api/3/search/jql", email, token,
                               json=payload, timeout=30)
            if res.status_code == 401:
                return jsonify({"error": "Jira auth failed (401). Check email + API token."}), 401
            if res.status_code == 404:
                return jsonify({"error": f"Jira project '{project}' or domain '{domain}' not found (404)."}), 404
            if res.status_code != 200:
                return jsonify({"error": f"Jira API Error ({res.status_code}): {res.text[:300]}"}), res.status_code

            res_json = res.json()
            issues.extend(res_json.get("issues", []))
            next_page_token = res_json.get("nextPageToken")
            if not next_page_token or res_json.get("isLast"):
                break

        DONE_ALIASES = (
            "done", "closed", "resolved", "completed", "complete", "released",
            "finished", "won't do", "wont do", "won't fix", "wont fix")

        def classify_status(s):
            name = (s.get("name") or "").lower()
            cat = (s.get("statusCategory", {}) or {}).get("key", "")
            if cat == "done" or any(a in name for a in DONE_ALIASES):
                return "Done"
            if "block" in name:
                return "Blocked"
            if "progress" in name or "review" in name or "testing" in name:
                return "In Progress"
            if "cancel" in name:
                return "Cancelled"
            return "To Do"

        def parse_date(s):
            if not s:
                return None
            try:
                return datetime.strptime(s[:10], '%Y-%m-%d')
            except Exception:
                return None

        def parse_time(s):
            if not s:
                return None
            try:
                return datetime.strptime(s[:19], '%Y-%m-%dT%H:%M:%S')
            except Exception:
                return None

        def is_done(f):
            return classify_status(f["status"]) == "Done"

        def story_points(f):
            return f.get("customfield_10016") or 0

        # Module 1: Task Progress
        status_counts = {"To Do": 0, "In Progress": 0, "Done": 0, "Blocked": 0, "Cancelled": 0}
        issue_types, completed_per_emp = {}, {}
        total_tasks = 0
        for i in issues:
            f = i["fields"]
            bucket = classify_status(f["status"])
            status_counts[bucket] += 1
            total_tasks += 1
            it = f["issuetype"]["name"]
            issue_types[it] = issue_types.get(it, 0) + 1
            assignee = f.get("assignee")
            aname = assignee["displayName"] if assignee else "Unassigned"
            if bucket == "Done":
                completed_per_emp[aname] = completed_per_emp.get(aname, 0) + 1

        completion_pct = round((status_counts["Done"] / total_tasks) * 100, 1) if total_tasks else 0
        tasks_remaining = total_tasks - status_counts["Done"] - status_counts["Cancelled"]

        # Module 2: Sprint Progress
        sprint_issues = {}
        for i in issues:
            f = i["fields"]
            sprint_field = f.get("sprint")
            sprint_name = "Unassigned Sprint"
            if isinstance(sprint_field, dict):
                sprint_name = sprint_field.get("name", sprint_name)
            elif isinstance(sprint_field, list) and sprint_field:
                sprint_name = sprint_field[-1].get("name", sprint_name)
            sprint_issues.setdefault(sprint_name, []).append(i)

        sprint_summary = []
        for sprint_name, s_issues in sprint_issues.items():
            s_done = sum(1 for i in s_issues if is_done(i["fields"]))
            s_committed = len(s_issues)
            sprint_summary.append({
                "sprint": sprint_name, "committed": s_committed, "completed": s_done,
                "carryover": s_committed - s_done,
                "completion_pct": round((s_done / s_committed) * 100, 1) if s_committed else 0,
                "planned_sp": sum(story_points(i["fields"]) for i in s_issues),
                "delivered_sp": sum(story_points(i["fields"]) for i in s_issues if is_done(i["fields"])),
                "velocity": s_done,
            })

        delta_days = max((end_dt - start_dt).days, 1)
        dates_array = [(start_dt + timedelta(days=i)).strftime('%b %d') for i in range(delta_days + 1)]
        burndown_remaining = []
        for day_idx in range(delta_days + 1):
            current_day = start_dt + timedelta(days=day_idx)
            remaining = 0
            for i in issues:
                f = i["fields"]
                created = parse_date(f.get("created"))
                resolved = parse_date(f.get("resolutiondate"))
                if created and created > current_day:
                    continue
                if resolved and resolved <= current_day:
                    continue
                remaining += 1
            burndown_remaining.append(remaining)

        # Module 3: Timeliness
        on_time, late, overdue_open, upcoming = 0, 0, 0, 0
        completion_deltas, overdue_deltas = [], []
        now = datetime.now()
        for i in issues:
            f = i["fields"]
            due = parse_date(f.get("duedate"))
            resolved = parse_date(f.get("resolutiondate"))
            created = parse_date(f.get("created"))
            if is_done(f) and resolved and created:
                completion_deltas.append((resolved - created).days)
            if due and resolved:
                if resolved <= due:
                    on_time += 1
                else:
                    late += 1
                    overdue_deltas.append((resolved - due).days)
            elif due and not resolved and not is_done(f):
                if due < now:
                    overdue_open += 1
                elif (due - now).days <= 7:
                    upcoming += 1

        avg_completion_days = round(sum(completion_deltas) / len(completion_deltas), 1) if completion_deltas else 0
        avg_days_overdue = round(sum(overdue_deltas) / len(overdue_deltas), 1) if overdue_deltas else 0
        due_date_compliance = round((on_time / (on_time + late)) * 100, 1) if (on_time + late) else 0

        # Module 4: Productivity
        sp_assigned = sum(story_points(i["fields"]) for i in issues)
        sp_completed = sum(story_points(i["fields"]) for i in issues if is_done(i["fields"]))
        sp_remaining = sp_assigned - sp_completed
        bugs_resolved = sum(1 for i in issues
                            if is_done(i["fields"]) and i["fields"]["issuetype"]["name"] == "Bug")
        features_delivered = sum(1 for i in issues
                                 if is_done(i["fields"]) and i["fields"]["issuetype"]["name"] == "Story")
        lead_times, cycle_times = [], []
        for i in issues:
            f = i["fields"]
            created, resolved = parse_time(f.get("created")), parse_time(f.get("resolutiondate"))
            if created and resolved:
                lead_times.append((resolved - created).total_seconds() / 86400)
        avg_cycle = round(sum(cycle_times) / len(cycle_times), 1) if cycle_times else 0
        avg_lead = round(sum(lead_times) / len(lead_times), 1) if lead_times else 0
        work_per_week = {}
        for i in issues:
            resolved = parse_date(i["fields"].get("resolutiondate"))
            if resolved:
                wk = resolved.strftime('%Y-W%U')
                work_per_week[wk] = work_per_week.get(wk, 0) + 1

        # Module 5: Blockers & Quality
        blocked_count = status_counts["Blocked"]
        open_bugs, high_priority, escalated, waiting_review = 0, 0, 0, 0
        bug_res_times = []
        for i in issues:
            f = i["fields"]
            it = f["issuetype"]["name"].lower()
            bucket = classify_status(f["status"])
            if it == "bug" and bucket != "Done":
                open_bugs += 1
            prio = (f.get("priority") or {}).get("name", "").lower()
            if prio in ("critical", "highest", "high"):
                high_priority += 1
            if "review" in (f["status"]["name"] or "").lower():
                waiting_review += 1
            if it == "bug" and is_done(f):
                c, r = parse_date(f.get("created")), parse_date(f.get("resolutiondate"))
                if c and r:
                    bug_res_times.append((r - c).days)
        avg_bug_resolution = round(sum(bug_res_times) / len(bug_res_times), 1) if bug_res_times else 0

        # Module 6: Workload
        assignee_stats = {}
        unassigned_count = 0
        for i in issues:
            f = i["fields"]
            bucket = classify_status(f["status"])
            assignee = f.get("assignee")
            aname = assignee["displayName"] if assignee else "Unassigned"
            if aname == "Unassigned":
                unassigned_count += 1
                continue
            if aname not in assignee_stats:
                assignee_stats[aname] = {
                    "todo": [], "inprogress": [], "done": [], "blocked": [],
                    "total": 0, "bugs": 0, "story_points": 0, "overdue": 0,
                    "high_priority": 0, "logged_hours": 0, "remaining_hours": 0,
                }
            s = assignee_stats[aname]
            s["total"] += 1
            s["story_points"] += story_points(f)
            if f["issuetype"]["name"] == "Bug":
                s["bugs"] += 1
            prio = (f.get("priority") or {}).get("name", "").lower()
            if prio in ("critical", "highest", "high"):
                s["high_priority"] += 1
            s["logged_hours"] += round((f.get("timespent") or 0) / 3600, 1)
            s["remaining_hours"] += round((f.get("timeestimate") or 0) / 3600, 1)
            due = parse_date(f.get("duedate"))
            if due and bucket != "Done" and due < now:
                s["overdue"] += 1
            issue_meta = {
                "summary": f["summary"],
                "key": i.get("key", ""),
                "updated": (f.get("updated") or f.get("resolutiondate") or f.get("created") or "")[:19],
            }
            if bucket == "Done":
                s["done"].append(issue_meta)
            elif bucket == "In Progress":
                s["inprogress"].append(issue_meta)
            elif bucket == "Blocked":
                s["blocked"].append(issue_meta)
            else:
                s["todo"].append(issue_meta)
        unassigned_summary = {"total": 0, "done": 0, "in_progress": 0, "blocked": 0, "story_points": 0}
        for i in issues:
            f = i["fields"]
            if f.get("assignee"):
                continue
            b = classify_status(f["status"])
            unassigned_summary["total"] += 1
            unassigned_summary["story_points"] += story_points(f)
            if b == "Done":
                unassigned_summary["done"] += 1
            elif b == "In Progress":
                unassigned_summary["in_progress"] += 1
            elif b == "Blocked":
                unassigned_summary["blocked"] += 1
        totals = [v["total"] for v in assignee_stats.values()]
        imbalance = 0
        if totals:
            mean = sum(totals) / len(totals)
            imbalance = round((sum((x - mean) ** 2 for x in totals) / len(totals)) ** 0.5, 1)

        # Module 7: Workflow
        started = sum(1 for i in issues if classify_status(i["fields"]["status"]) in ("In Progress", "Blocked"))
        in_review = sum(1 for i in issues if "review" in (i["fields"]["status"]["name"] or "").lower())
        completed = status_counts["Done"]
        update_frequency = {}
        for i in issues:
            upd = parse_date(i["fields"].get("updated"))
            if upd:
                dk = upd.strftime('%b %d')
                update_frequency[dk] = update_frequency.get(dk, 0) + 1

        # Module 8: Project Contribution
        project_breakdown = {}
        for i in issues:
            f = i["fields"]
            pname = f.get("project", {}).get("name", "Unknown")
            assignee = f.get("assignee")
            aname = assignee["displayName"] if assignee else "Unassigned"
            project_breakdown.setdefault(pname, {}).setdefault(aname, {"tasks": 0, "sp": 0, "done": 0})
            project_breakdown[pname][aname]["tasks"] += 1
            project_breakdown[pname][aname]["sp"] += story_points(f)
            if is_done(f):
                project_breakdown[pname][aname]["done"] += 1

        return jsonify({
            "dates_array": dates_array, "tasks_per_date": [0] * len(dates_array),
            "assignee_stats": assignee_stats, "status_counts": status_counts,
            "unassigned_count": unassigned_count, "issue_types": issue_types,
            "avg_cycle_time": avg_lead, "sprint_progress": completion_pct,
            "total_tasks": total_tasks, "total_done": status_counts["Done"],
            "total_in_progress": status_counts["In Progress"], "total_overdue": overdue_open,
            "task_progress": {
                "total": total_tasks, "completed": status_counts["Done"],
                "in_progress": status_counts["In Progress"], "todo": status_counts["To Do"],
                "cancelled": status_counts["Cancelled"], "completion_pct": completion_pct,
                "remaining": tasks_remaining, "completed_per_employee": completed_per_emp,
                "issue_types": issue_types,
            },
            "sprint_progress": {
                "sprints": sprint_summary,
                "burndown": {"dates": dates_array, "remaining": burndown_remaining},
            },
            "timeliness": {
                "on_time": on_time, "late": late, "overdue_open": overdue_open,
                "upcoming_deadlines": upcoming, "avg_completion_days": avg_completion_days,
                "avg_days_overdue": avg_days_overdue, "compliance_rate": due_date_compliance,
            },
            "productivity": {
                "sp_assigned": sp_assigned, "sp_completed": sp_completed,
                "sp_remaining": sp_remaining, "bugs_resolved": bugs_resolved,
                "features_delivered": features_delivered,
                "avg_cycle_time": avg_cycle, "avg_lead_time": avg_lead,
                "work_per_week": work_per_week,
            },
            "quality": {
                "blocked": blocked_count, "open_bugs": open_bugs,
                "high_priority": high_priority, "escalated": escalated,
                "waiting_review": waiting_review,
                "avg_bug_resolution_days": avg_bug_resolution,
            },
            "workload": {
                "unassigned": unassigned_count, "imbalance_score": imbalance,
                "unassigned_summary": unassigned_summary,
                "per_employee": assignee_stats,
            },
            "workflow": {
                "started": started, "in_review": in_review, "completed": completed,
                "update_frequency": update_frequency,
            },
            "project_contribution": project_breakdown,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/jira/charts", methods=["POST"])
def api_jira_charts():
    data = request.json or {}
    email, token = data.get("jiraEmail"), data.get("jiraToken")
    domain = _clean_domain(data.get("jiraDomain"))
    project = data.get("project")
    if not all([email, token, domain, project]):
        return jsonify({"error": "Missing Jira credentials or project"}), 400

    jql = f"project = '{project}' ORDER BY updated DESC"
    fields = ["status", "priority", "issuetype", "assignee", "resolutiondate"]
    try:
        res = jira_request("POST", domain, "/rest/api/3/search/jql", email, token,
                           json={"jql": jql, "maxResults": 500, "fields": fields}, timeout=30)
        if res.status_code != 200:
            return jsonify({"error": res.text[:300]}), res.status_code
        issues = res.json().get("issues", [])
        status_dist, priority_dist, type_dist, assignee_load, weekly_completion = {}, {}, {}, {}, {}
        for i in issues:
            f = i["fields"]
            status_dist[f["status"]["name"]] = status_dist.get(f["status"]["name"], 0) + 1
            prio = (f.get("priority") or {}).get("name", "None")
            priority_dist[prio] = priority_dist.get(prio, 0) + 1
            it = f["issuetype"]["name"]
            type_dist[it] = type_dist.get(it, 0) + 1
            aname = f["assignee"]["displayName"] if f.get("assignee") else "Unassigned"
            if aname != "Unassigned":
                assignee_load[aname] = assignee_load.get(aname, 0) + 1
            if f.get("resolutiondate"):
                try:
                    week = datetime.strptime(f["resolutiondate"][:10], '%Y-%m-%d').strftime('%Y-W%U')
                    weekly_completion[week] = weekly_completion.get(week, 0) + 1
                except Exception:
                    pass
        return jsonify({
            "status_distribution": status_dist,
            "priority_distribution": priority_dist,
            "issue_type_distribution": type_dist,
            "assignee_load": assignee_load,
            "weekly_completion": weekly_completion,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/jira/notifications", methods=["POST"])
def api_jira_notifications():
    data = request.json or {}
    email = data.get("jiraEmail")
    token = data.get("jiraToken")
    domain = _clean_domain(data.get("jiraDomain"))
    project = data.get("project")
    if not all([email, token, domain, project]):
        return jsonify({"error": "Missing Jira credentials or project"}), 400

    jql = f"project = '{project}' ORDER BY updated DESC"
    payload = {
        "jql": jql, "maxResults": 20,
        "fields": ["summary", "status", "assignee", "updated", "issuetype"],
    }
    try:
        res = jira_request("POST", domain, "/rest/api/3/search/jql", email, token,
                           json=payload, timeout=30)
        issues = res.json().get("issues", [])
        notifications = []
        for i in issues:
            updated_dt = datetime.strptime(i["fields"]["updated"][:19], '%Y-%m-%dT%H:%M:%S')
            if (datetime.utcnow() - updated_dt).total_seconds() < 172800:
                assignee = i["fields"].get("assignee")
                notifications.append({
                    "id": i["key"],
                    "summary": i["fields"]["summary"],
                    "status": i["fields"]["status"]["name"],
                    "assignee": assignee["displayName"] if assignee else "Unassigned",
                    "time": updated_dt.strftime('%b %d, %H:%M'),
                    "type": i["fields"]["issuetype"]["name"],
                })
        return jsonify({"notifications": notifications})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/jira/weekly-report", methods=["POST"])
def api_jira_weekly_report():
    data = request.json or {}
    api_key = data.get("llmApiKey")
    jira_data = data.get("jiraData", {})
    if not api_key:
        return jsonify({"error": "AI API Key missing."}), 400
    prompt = f"""
    You are an Engineering Manager writing a Weekly Performance Report for stakeholders.
    Data for the week:
    - Total Tasks: {jira_data.get('total_tasks')}
    - Completed: {jira_data.get('total_done')}
    - In Progress: {jira_data.get('total_in_progress')}
    - Overdue: {jira_data.get('total_overdue')}
    - Blocked: {jira_data.get('status_counts', {}).get('Blocked', 0)}
    - Sprint Progress: {jira_data.get('sprint_progress')}%
    INSTRUCTIONS: Write a concise report with: 1. **Executive Summary** 2. **Completed Work** 3. **Risks & Blockers** 4. **Next Steps**. Format as Markdown using ### headers.
    """
    try:
        res = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent?key={api_key}",
            json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=60,
        )
        res_json = res.json()
        if "error" in res_json:
            return jsonify({"error": f"API Error: {res_json['error'].get('message')}"}), 400
        if "candidates" not in res_json:
            return jsonify({"error": "Invalid AI response."}), 500
        return jsonify({"report": res_json["candidates"][0]["content"]["parts"][0]["text"]})
    except Exception as e:
        return jsonify({"error": f"Server Error: {str(e)}"}), 500


# ==========================================
# SLACK INTEGRATION
# ==========================================
@app.route("/api/slack/channels", methods=["POST"])
def api_slack_channels():
    data = request.json or {}
    token = data.get("slackToken")
    if not token:
        return jsonify({"error": "Missing Slack Token"}), 400
    if token.startswith("xoxe."):
        return jsonify({"error": "App-level tokens not supported. Use xoxb- or xoxp-."}), 400

    headers = {"Authorization": f"Bearer {token}"}
    try:
        res = requests.get(
            "https://slack.com/api/conversations.list?types=public_channel,private_channel&exclude_archived=true&limit=1000",
            headers=headers, timeout=15,
        ).json()
        if not res.get("ok"):
            return jsonify({"error": f"Slack Error: {res.get('error')}"}), 400

        channels = [
            {"id": c["id"], "name": c.get("name"), "is_private": c.get("is_private", False)}
            for c in res.get("channels", [])
        ]
        channels.sort(key=lambda x: (x["name"] or "").lower())
        return jsonify({"channels": channels, "total_active_channels": len(channels)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


CAL_KEYWORDS = (
    "calendar", "meeting", "zoom", "meet.google", "huddle", "invited you",
    "event", "scheduled", "standup", "sync"
)


def _extract_meeting(msg):
    if msg.get("subtype") == "huddle_thread":
        return "Slack Huddle"

    for block in msg.get("blocks", []) or []:
        btype = block.get("type")
        if btype == "header":
            txt = (block.get("text", {}) or {}).get("text", "")
            if txt and any(k in txt.lower() for k in CAL_KEYWORDS):
                return txt.strip()
        if btype == "section":
            txt = (block.get("text", {}) or {}).get("text", "")
            if txt and any(k in txt.lower() for k in CAL_KEYWORDS):
                return txt.strip()[:80]
        if btype == "rich_text":
            if any(k in json.dumps(block).lower() for k in CAL_KEYWORDS):
                return (msg.get("text") or "Calendar Event")[:80]

    for att in msg.get("attachments", []) or []:
        title = (att.get("title") or "").strip()
        from_url = (att.get("from_url") or "").lower()
        pretext = (att.get("pretext") or "").lower()
        text_att = (att.get("text") or "").lower()
        if title and (any(k in title.lower() for k in CAL_KEYWORDS)
                      or "calendar" in from_url or "calendar" in pretext):
            return title
        if "calendar" in from_url or "calendar" in pretext or "calendar" in text_att:
            return title or "Calendar Event"

    if any(k in (msg.get("text") or "").lower() for k in CAL_KEYWORDS):
        return (msg.get("text") or "")[:80]
    return None


SLACK_MAX_MESSAGES = 5000   # newest messages read per request
SLACK_MAX_THREADS = 60      # threads whose replies are read per request


def _slack_get(method: str, token: str, params: dict = None, retries: int = 3) -> dict:
    """Call a Slack Web API method, waiting out rate limits (HTTP 429) instead of failing."""
    for attempt in range(retries + 1):
        res = requests.get(f"https://slack.com/api/{method}", params=params or {},
                           headers={"Authorization": f"Bearer {token}"}, timeout=20)
        if res.status_code == 429 and attempt < retries:
            try:
                wait = int(res.headers.get("Retry-After", "2"))
            except ValueError:
                wait = 2
            time.sleep(min(max(wait, 1), 10))
            continue
        try:
            return res.json()
        except ValueError:
            return {"ok": False, "error": f"bad_response_{res.status_code}"}
    return {"ok": False, "error": "ratelimited"}


def _slack_history(token: str, channel_id: str, oldest=None, latest=None):
    """Every top-level message in the window, following Slack's pagination.
    Returns (messages, error, truncated)."""
    out, cursor = [], None
    while True:
        params = {"channel": channel_id, "limit": 200}
        if oldest is not None:
            params["oldest"] = f"{oldest:.6f}"
        if latest is not None:
            params["latest"] = f"{latest:.6f}"
        if cursor:
            params["cursor"] = cursor
        page = _slack_get("conversations.history", token, params)
        if not page.get("ok"):
            return None, page.get("error", "unknown_error"), False
        out.extend(page.get("messages", []))
        cursor = (page.get("response_metadata") or {}).get("next_cursor")
        if not page.get("has_more") or not cursor:
            return out, None, False
        if len(out) >= SLACK_MAX_MESSAGES:
            return out, None, True


def _slack_thread_replies(token: str, channel_id: str, parents: list, oldest=None, latest=None):
    """Replies inside threads. conversations.history never returns these, so a channel where
    people mostly talk in threads looked empty. Returns (replies, threads_skipped)."""
    threads = [m for m in parents if m.get("reply_count") and m.get("thread_ts") == m.get("ts")]
    threads.sort(key=lambda m: float(m.get("latest_reply") or m.get("ts", 0)), reverse=True)
    picked = threads[:SLACK_MAX_THREADS]

    def read(parent):
        replies, cursor = [], None
        while True:
            params = {"channel": channel_id, "ts": parent["ts"], "limit": 200}
            if cursor:
                params["cursor"] = cursor
            page = _slack_get("conversations.replies", token, params)
            if not page.get("ok"):
                break
            replies.extend(r for r in page.get("messages", []) if r.get("ts") != parent["ts"])
            cursor = (page.get("response_metadata") or {}).get("next_cursor")
            if not page.get("has_more") or not cursor:
                break
        return replies

    out = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for replies in pool.map(read, picked):
            for r in replies:
                t = float(r.get("ts", 0))
                if (oldest is None or t >= oldest) and (latest is None or t <= latest):
                    out.append(r)
    return out, max(0, len(threads) - len(picked))


@app.route("/api/slack/data", methods=["POST"])
def api_slack_data():
    data = request.json or {}
    token, channel_id = data.get("slackToken"), data.get("channel")
    start_date, end_date = data.get("start_date"), data.get("end_date")
    jira_project = data.get("jiraProject")
    mention_threshold = int(data.get("mentionThreshold", 2))
    work_start, work_end = int(data.get("workStart", 9)), int(data.get("workEnd", 17))
    if not token or not channel_id:
        return jsonify({"error": "Missing Token or Channel"}), 400

    headers = {"Authorization": f"Bearer {token}"}
    users_res = requests.get("https://slack.com/api/users.list?limit=1000",
                             headers=headers, timeout=15).json()
    user_map = {}
    if users_res.get("ok"):
        for u in users_res.get("members", []):
            profile = u.get("profile", {})
            user_map[u["id"]] = (
                profile.get("display_name") or profile.get("real_name")
                or u.get("real_name") or u.get("name") or u["id"]
            )

    info_res = requests.get(
        f"https://slack.com/api/conversations.info?channel={channel_id}",
        headers=headers, timeout=15).json()
    channel_label = channel_id
    if info_res.get("ok"):
        ch = info_res["channel"]
        channel_label = ch.get("name") or channel_id

    # "All Time" arrives with no dates. It used to silently become the last 7 days.
    all_time = not (start_date and end_date)
    if all_time:
        start_dt, end_dt = None, datetime.now()
        oldest = latest = None
    else:
        start_dt = datetime.strptime(start_date, '%Y-%m-%d')
        end_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59, second=59)
        oldest, latest = start_dt.timestamp(), end_dt.timestamp()

    history, err, truncated = _slack_history(token, channel_id, oldest, latest)
    if history is None:
        if err == "not_in_channel":
            msg = ("The Slack app is not a member of this channel. In Slack, open the channel and add the app "
                   "(Integrations, then Add apps), or connect with a user token (xoxp-).")
        elif err == "missing_scope":
            msg = ("The Slack token cannot read this channel's messages. Add channels:history (public channels) "
                   "or groups:history (private channels) under OAuth & Permissions, then reinstall the app.")
        elif err == "channel_not_found":
            msg = "Slack cannot find this channel. It may be private, archived or deleted."
        else:
            msg = f"Slack API error: {err}"
        return jsonify({"error": msg}), 400

    thread_replies, threads_skipped = _slack_thread_replies(token, channel_id, history, oldest, latest)
    seen_ts, raw_messages = set(), []
    for m in history + thread_replies:
        if m.get("ts") in seen_ts:
            continue
        seen_ts.add(m.get("ts"))
        raw_messages.append(m)
    raw_messages.sort(key=lambda x: float(x.get("ts", 0)))
    if all_time:
        start_dt = (datetime.fromtimestamp(float(raw_messages[0]["ts"])) if raw_messages
                    else end_dt - timedelta(days=7))

    messages, user_stats = [], {}
    BLOCKER_WORDS = {"blocked", "blocker", "stuck", "error", "fail", "broken", "issue", "bug"}
    HELP_WORDS = {"help", "how do i", "anyone know", "question", "need assistance", "support"}
    LATE_WORDS = {"late", "running late", "delayed", "be there in", "miss the start", "miss first"}
    DECLINE_WORDS = {"can't make", "cannot make", "won't be", "not attending", "miss", "skip",
                     "conflict", "unable"}
    ATTEND_WORDS = {"yes", "i'll be", "i will be", "see you", "confirmed", "attending", "joining",
                    "will attend", "yep", "sure"}
    interactions, blockers_issues, help_requests, poor_comm_users = {}, [], [], []
    hourly_activity = {i: 0 for i in range(24)}
    user_blockers, user_help_requests = {}, {}
    after_hours_log, jira_sync_trend, meetings = [], {}, []
    mention_tracker = {}

    for msg in raw_messages:
        if msg.get("subtype") in ("channel_join", "channel_leave"):
            continue
        text = msg.get("text", "")
        user_id = msg.get("user", "Bot")
        user_name = user_map.get(user_id, user_id)
        ts = float(msg.get("ts", 0))
        dt_obj = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone()
        msg_time_str = dt_obj.strftime('%b %d, %H:%M')
        msg_date_str = dt_obj.strftime('%b %d')
        msg_hour = dt_obj.hour
        is_working_hours = work_start <= msg_hour < work_end
        hourly_activity[msg_hour] += 1
        if msg_date_str not in jira_sync_trend:
            jira_sync_trend[msg_date_str] = 0
        if not is_working_hours:
            after_hours_log.append({
                "user": user_name, "time": msg_time_str,
                "text": text[:60] + ("..." if len(text) > 60 else ""),
            })

        meeting_title = _extract_meeting(msg)
        if meeting_title:
            attendees, late, declined, no_response = [], [], [], []
            duration_mins = 0

            if msg.get("subtype") == "huddle_thread":
                duration_match = re.search(r'·\s*(\d+)\s*(minute|hour)', (text or "").lower())
                if duration_match:
                    val = int(duration_match.group(1))
                    if "hour" in duration_match.group(2):
                        val *= 60
                    duration_mins = val
                huddle_users = re.findall(r'<@([A-Z0-9]+)>', json.dumps(msg.get("blocks", [])))
                if huddle_users:
                    attendees = [user_map.get(uid, uid) for uid in huddle_users]
                else:
                    attendees = ["Participant(s)"]
                thread_res = requests.get(
                    f"https://slack.com/api/conversations.replies?channel={channel_id}&ts={msg.get('ts')}",
                    headers=headers)
                thread_data = thread_res.json()
                if thread_data.get("ok"):
                    for reply in thread_data.get("messages", []):
                        if reply.get("ts") == msg.get("ts"):
                            continue
                        r_user = user_map.get(reply.get("user"), "Unknown")
                        r_text = reply.get("text", "").lower()
                        if any(w in r_text for w in DECLINE_WORDS):
                            declined.append(r_user)
                        elif any(w in r_text for w in LATE_WORDS):
                            late.append(r_user)
                        elif any(w in r_text for w in ATTEND_WORDS):
                            attendees.append(r_user)
            else:
                thread_res = requests.get(
                    f"https://slack.com/api/conversations.replies?channel={channel_id}&ts={msg.get('ts')}",
                    headers=headers)
                thread_data = thread_res.json()
                if thread_data.get("ok"):
                    repliers = set()
                    for reply in thread_data.get("messages", []):
                        if reply.get("ts") == msg.get("ts"):
                            continue
                        r_user = user_map.get(reply.get("user"), "Unknown")
                        r_text = reply.get("text", "").lower()
                        repliers.add(r_user)
                        if any(w in r_text for w in DECLINE_WORDS):
                            declined.append(r_user)
                        elif any(w in r_text for w in LATE_WORDS):
                            late.append(r_user)
                        elif any(w in r_text for w in ATTEND_WORDS):
                            attendees.append(r_user)
                        else:
                            attendees.append(r_user)
                    for m in user_map.values():
                        if m not in repliers and m != user_name and m != "Team Pulse":
                            no_response.append(m)

            attendees = [a for a in attendees if a not in declined]

            meetings.append({
                "time": msg_time_str, "sender": user_name, "text": meeting_title,
                "attendees": list(set(attendees)), "late": list(set(late)),
                "declined": list(set(declined)), "no_response": list(set(no_response))[:5],
                "duration": duration_mins,
            })

        is_blocker = any(w in text.lower() for w in BLOCKER_WORDS)
        is_help = any(w in text.lower() for w in HELP_WORDS)
        if is_blocker:
            blockers_issues.append({"user": user_name, "text": text[:100], "time": msg_time_str})
            user_blockers[user_name] = user_blockers.get(user_name, 0) + 1
        if is_help:
            help_requests.append({"user": user_name, "text": text[:100], "time": msg_time_str})
            user_help_requests[user_name] = user_help_requests.get(user_name, 0) + 1
        if user_name not in user_stats:
            user_stats[user_name] = {"messages": 0, "help_requests": 0, "blockers": 0}
        user_stats[user_name]["messages"] += 1
        if is_help:
            user_stats[user_name]["help_requests"] += 1
        if is_blocker:
            user_stats[user_name]["blockers"] += 1

        thread_ts = msg.get("thread_ts")
        if thread_ts and thread_ts != msg.get("ts"):
            for target_user, mentions in mention_tracker.items():
                for m in mentions:
                    if str(m['ts']) == thread_ts:
                        m['replied'] = True

        mentioned_ids = re.findall(r'<@([A-Z0-9]+)>', text)
        is_pending_reply = False
        for mid in mentioned_ids:
            m_name = user_map.get(mid, mid)
            if m_name != user_name:
                mention_tracker.setdefault(m_name, []).append({
                    'ts': msg.get("ts"), 'time': msg_time_str, 'replied': False,
                    'msg_time': ts, 'is_working_hours': is_working_hours,
                })
                interactions.setdefault(user_name, {}).setdefault(m_name, 0)
                interactions[user_name][m_name] += 1
                is_pending_reply = True
        if user_name in mention_tracker:
            for m in mention_tracker[user_name]:
                if not m['replied']:
                    m['replied'] = True

        clean_text = re.sub(r'<@([A-Z0-9]+)>',
                            lambda m: f"@{user_map.get(m.group(1), m.group(1))}", text)
        if "interactive elements" in clean_text.lower() and meeting_title:
            clean_text = f"📅 {meeting_title}"
        messages.append({
            "type": "slack", "timestamp": ts, "display_time": msg_time_str,
            "user": user_name, "text": clean_text[:150],
            "is_blocker": is_blocker, "is_help": is_help, "is_pending": is_pending_reply,
        })

    for uname, mentions in mention_tracker.items():
        unanswered = sum(1 for m in mentions if not m['replied'] and m['is_working_hours'])
        if unanswered > 0:
            poor_comm_users.append({
                "user": uname, "mentions": unanswered,
                "status": "Critical" if unanswered >= mention_threshold else "Warning",
            })

    jira_tasks = []
    if jira_project and data.get("jiraEmail"):
        j_email = data.get("jiraEmail")
        j_token = data.get("jiraToken")
        j_domain = _clean_domain(data.get("jiraDomain"))
        jql = f"project = '{jira_project}' AND updated >= '{start_dt.strftime('%Y-%m-%d')}' ORDER BY updated DESC"
        try:
            j_res = jira_request(
                "POST", j_domain, "/rest/api/3/search/jql", j_email, j_token,
                json={"jql": jql, "maxResults": 50,
                      "fields": ["summary", "status", "assignee", "updated", "issuetype", "duedate"]},
                timeout=20,
            )
            for i in j_res.json().get("issues", []):
                upd_dt = datetime.strptime(i["fields"]["updated"][:19], '%Y-%m-%dT%H:%M:%S')
                assignee = i["fields"].get("assignee")
                aname = assignee["displayName"] if assignee else "Unassigned"
                status = i["fields"]["status"]["name"]
                j_date_str = upd_dt.strftime('%b %d')
                if j_date_str in jira_sync_trend:
                    jira_sync_trend[j_date_str] += 1
                if "done" in status.lower():
                    act = f"COMPLETED: [{i['key']}] {i['fields']['summary']}"
                elif "progress" in status.lower():
                    act = f"IN PROGRESS: [{i['key']}] {i['fields']['summary']}"
                else:
                    act = f"ASSIGNED: [{i['key']}] {i['fields']['summary']}"
                jira_tasks.append({
                    "type": "jira", "timestamp": upd_dt.timestamp(),
                    "display_time": upd_dt.strftime('%b %d, %H:%M'),
                    "user": aname, "text": act,
                    "is_blocker": False, "is_help": False, "is_pending": False,
                    "issue_type": i["fields"]["issuetype"]["name"],
                })
        except Exception:
            pass

    unified_timeline = sorted(messages + jira_tasks, key=lambda x: x["timestamp"], reverse=True)
    chart_start = max(start_dt, end_dt - timedelta(days=120))  # keep the daily chart readable
    delta_days = max((end_dt - chart_start).days, 1)
    dates_array = [(chart_start + timedelta(days=i)).strftime('%b %d') for i in range(delta_days + 1)]
    daily_activity = {d: 0 for d in dates_array}
    for m in messages:
        d_str = datetime.fromtimestamp(m["timestamp"], tz=timezone.utc).astimezone().strftime('%b %d')
        if d_str in daily_activity:
            daily_activity[d_str] += 1

    total_meetings = len(meetings)
    attended_count = 0
    missed_count = 0
    late_count = 0
    huddle_count = 0

    for m in meetings:
        if "huddle" in m.get("text", "").lower():
            huddle_count += 1
        if len(m.get("attendees", [])) > 0:
            attended_count += 1
        elif len(m.get("declined", [])) > 0:
            missed_count += 1
        else:
            missed_count += 1
        if len(m.get("late", [])) > 0:
            late_count += 1

    attendance_pct = round((attended_count / total_meetings * 100), 1) if total_meetings > 0 else 0

    meeting_charts = {
        "attendance": {"labels": ["Attended", "Missed"], "data": [attended_count, missed_count]},
        "punctuality": {"labels": ["On Time", "Late Arrivals"],
                        "data": [attended_count - late_count, late_count]},
        "types": {"labels": ["Huddles/Standups", "Standard Meetings"],
                  "data": [huddle_count, total_meetings - huddle_count]},
    }

    notes = []
    if not messages:
        newest = _slack_get("conversations.history", token, {"channel": channel_id, "limit": 1})
        newest_msgs = (newest.get("messages") or []) if newest.get("ok") else []
        if not newest_msgs:
            notes.append("This channel has no messages yet.")
        elif all_time:
            notes.append("No readable messages were found in this channel.")
        else:
            when = datetime.fromtimestamp(float(newest_msgs[0]["ts"])).strftime('%b %d, %Y')
            notes.append(f"No messages between {start_date} and {end_date}. The latest message in this channel "
                         f"is from {when}. Choose a longer time range at the top to include it.")
    if truncated:
        notes.append(f"This channel has more than {SLACK_MAX_MESSAGES} messages in this range, "
                     "so only the newest ones are counted.")
    if threads_skipped:
        notes.append(f"Replies from {threads_skipped} older threads were skipped to stay within Slack's rate limits.")

    return jsonify({
        "notice": " ".join(notes),
        "thread_replies": len(thread_replies),
        "channel_label": channel_label, "channel_type": "channel",
        "unified_timeline": unified_timeline,
        "active_employees": len(user_stats), "total_messages": len(messages),
        "blockers_issues": list(reversed(blockers_issues)),
        "help_requests": list(reversed(help_requests)),
        "daily_activity": daily_activity, "interactions": interactions,
        "user_stats": user_stats, "poor_comm_users": poor_comm_users,
        "hourly_activity": hourly_activity,
        "user_blockers": user_blockers, "user_help_requests": user_help_requests,
        "jira_sync_trend": jira_sync_trend,
        "after_hours_log": list(reversed(after_hours_log)),
        "meetings": list(reversed(meetings)),
        "meeting_charts": meeting_charts, "total_meetings": total_meetings,
        "attendance_pct": attendance_pct,
    })


@app.route("/api/slack/lists", methods=["POST"])
def api_slack_lists():
    data = request.json or {}
    token = data.get("slackToken")
    list_id = data.get("listId")
    if not token or not list_id:
        return jsonify({"error": "Missing Token or List ID"}), 400

    headers = {"Authorization": f"Bearer {token}"}
    try:
        user_map = {}
        try:
            users_res = requests.get("https://slack.com/api/users.list?limit=1000",
                                     headers=headers, timeout=10).json()
            if users_res.get("ok"):
                for u in users_res.get("members", []):
                    user_map[u["id"]] = (
                        u.get("real_name") or u.get("profile", {}).get("display_name")
                        or u.get("name") or u["id"])
        except Exception:
            pass

        time.sleep(0.3)

        res = requests.get(
            f"https://slack.com/api/slackLists.items.list?list_id={list_id}&limit=100",
            headers=headers, timeout=15)
        if res.status_code != 200:
            return jsonify({"error": "Slack dropped the connection. Wait 30 seconds and try again."}), 429

        items = res.json().get("items", [])
        COL_NAME = "Col0CBP5VQTDY"
        COL_ASSIGNEE = "Col01"
        COL_STATUS = "Col0CBMCGFD1C"
        COL_PRIORITY = "Col0CBJ2P2HRB"
        COL_DATE = "Col02"
        STATUS_MAP = {
            "Opt7MNHB19N": "Not Started", "OptXBPNOYKC": "In-Progress",
            "OptEY5M00J3": "Blocked", "OptDoneID01": "Done",
        }
        PRIORITY_MAP = {"1": "Low", "2": "Medium", "3": "High"}

        parsed_rows = []
        for item in items:
            row_data = {"Task Name": "-", "Assignee": "-", "Status": "-",
                        "Priority": "-", "Due Date": "-"}
            for field in item.get("fields", []):
                col_id = field.get("column_id")
                val = field.get("value")
                txt = field.get("text") or ""
                if col_id == COL_NAME:
                    row_data["Task Name"] = txt
                elif col_id == COL_ASSIGNEE:
                    row_data["Assignee"] = user_map.get(val, val) if val else "-"
                elif col_id == COL_DATE:
                    row_data["Due Date"] = val or "-"
                elif col_id == COL_PRIORITY:
                    row_data["Priority"] = PRIORITY_MAP.get(str(val), val)
                elif col_id == COL_STATUS:
                    row_data["Status"] = STATUS_MAP.get(val, val)
            parsed_rows.append(row_data)

        return jsonify({
            "title": "Project Tracker",
            "columns": ["Task Name", "Assignee", "Status", "Priority", "Due Date"],
            "rows": parsed_rows,
        })
    except Exception as e:
        return jsonify({"error": f"Server Exception: {str(e)}"}), 500


@app.route("/api/slack/feedback-list", methods=["POST"])
def api_slack_feedback_list():
    data = request.json or {}
    token = data.get("slackToken")
    list_id = data.get("listId")
    if not token or not list_id:
        return jsonify({"error": "Missing Token or List ID"}), 400

    headers = {"Authorization": f"Bearer {token}"}
    try:
        user_map = {}
        try:
            users_res = requests.get("https://slack.com/api/users.list?limit=1000",
                                     headers=headers, timeout=10).json()
            if users_res.get("ok"):
                for u in users_res.get("members", []):
                    user_map[u["id"]] = (
                        u.get("real_name") or u.get("profile", {}).get("display_name")
                        or u.get("name") or u["id"])
        except Exception:
            pass

        time.sleep(0.3)

        res = requests.get(
            f"https://slack.com/api/slackLists.items.list?list_id={list_id}&limit=100",
            headers=headers, timeout=15)
        if res.status_code != 200:
            return jsonify({"error": "Slack dropped the connection. Wait 30 seconds and try again."}), 429

        items = res.json().get("items", [])
        COL_NAME = "Col0CCP3VNLD6"
        COL_DETAILS = "Col0CBWKAGE81"
        COL_STATUS = "Col0CBNFJMKKM"
        COL_TYPE = "Col0CBSPFURAS"
        COL_SEVERITY = "Col0CBUGVA30A"
        COL_SUBMITTED = "Col0CBYDC1J5S"
        COL_DATE = "Col0CBDB657BR"
        STATUS_MAP = {"OptE8NKVEMS": "New", "OptJPWT0XG1": "In progress",
                      "OptHEIW3N2N": "Done", "OptV7WVVAJW": "Not started"}
        TYPE_MAP = {"OptBL0E6JF0": "Pain Point", "OptQEWAH0XH": "Design Note",
                    "OptH6UI70MI": "Praise", "OptTS5IYVZ3": "Bug"}
        SEVERITY_MAP = {"Opt5FBTXK94": "Medium", "Opt17PB21QD": "Low",
                        "OptH6UI70MI": "Low", "Opt1WMFB76Z": "Low", "OptHighID": "High"}

        def time_ago(ts):
            try:
                if ts > 99999999999:
                    ts = ts / 1000
                diff = int(datetime.now().timestamp() - ts)
                if diff < 60:
                    return "Just now"
                elif diff < 3600:
                    return f"{diff // 60} minutes ago"
                elif diff < 86400:
                    return f"{diff // 3600} hours ago"
                else:
                    return f"{diff // 86400} days ago"
            except Exception:
                return str(ts)

        parsed_rows = []
        for item in items:
            row_data = {"Feedback": "-", "Details": "-", "Type": "-", "Severity": "-",
                        "Submitted By": "-", "Date submitted": "-",
                        "Assignee": "-", "Status": "-"}
            for field in item.get("fields", []):
                col_id = field.get("column_id")
                val = field.get("value")
                txt = field.get("text") or ""
                if col_id == COL_NAME:
                    row_data["Feedback"] = txt
                elif col_id == COL_DETAILS:
                    row_data["Details"] = txt
                elif col_id == COL_STATUS:
                    row_data["Status"] = STATUS_MAP.get(val, val)
                elif col_id == COL_TYPE:
                    row_data["Type"] = TYPE_MAP.get(val, val)
                elif col_id == COL_SEVERITY:
                    row_data["Severity"] = SEVERITY_MAP.get(val, val)
                elif col_id == COL_SUBMITTED:
                    row_data["Submitted By"] = user_map.get(val, val)
                elif col_id == COL_DATE:
                    row_data["Date submitted"] = time_ago(val)
            parsed_rows.append(row_data)

        return jsonify({
            "title": "Feedback Tracker",
            "columns": ["Feedback", "Details", "Type", "Severity", "Submitted By",
                        "Date submitted", "Assignee", "Status"],
            "rows": parsed_rows,
        })
    except Exception as e:
        return jsonify({"error": f"Server Exception: {str(e)}"}), 500


@app.route("/api/slack/bug-list", methods=["POST"])
def api_slack_bug_list():
    data = request.json or {}
    token = data.get("slackToken")
    list_id = data.get("listId")
    if not token or not list_id:
        return jsonify({"error": "Missing Token or List ID"}), 400

    headers = {"Authorization": f"Bearer {token}"}
    try:
        user_map = {}
        try:
            users_res = requests.get("https://slack.com/api/users.list?limit=1000",
                                     headers=headers, timeout=10).json()
            if users_res.get("ok"):
                for u in users_res.get("members", []):
                    user_map[u["id"]] = (
                        u.get("real_name") or u.get("profile", {}).get("display_name")
                        or u.get("name") or u["id"])
        except Exception:
            pass

        time.sleep(0.3)

        res = requests.get(
            f"https://slack.com/api/slackLists.items.list?list_id={list_id}&limit=100",
            headers=headers, timeout=15)
        if res.status_code != 200:
            return jsonify({"error": "Slack dropped the connection. Wait 30 seconds and try again."}), 429

        items = res.json().get("items", [])
        COL_NAME = "Col0CCPSYDVRN"
        COL_DETAILS = "Col0CBZ70MSDS"
        COL_STATUS = "Col0CBVAJ282E"
        COL_SEVERITY = "Col0CBQ7BADE1"
        COL_SUBMITTED = "Col0CBE4UR71V"
        COL_DATE = "Col0CBP97CNUB"
        STATUS_MAP = {"OptLKAALRN6": "New", "OptBGGH4NI6": "Triaged",
                      "OptWFPDVRZC": "In progress", "OptBIXZNMOQ": "Blocked",
                      "OptGRXMI4IB": "Done", "OptX5I78P5H": "Backlog"}
        SEVERITY_MAP = {"OptT6D4G0LP": "High", "OptYYB79DT0": "Medium",
                        "Opt1U1H8FRP": "Low", "OptBIXZNMOQ": "Low", "OptGRXMI4IB": "Low"}

        def time_ago(ts):
            try:
                if ts > 99999999999:
                    ts = ts / 1000
                diff = int(datetime.now().timestamp() - ts)
                if diff < 60:
                    return "Just now"
                elif diff < 3600:
                    return f"{diff // 60} minutes ago"
                elif diff < 86400:
                    return f"{diff // 3600} hours ago"
                else:
                    return f"{diff // 86400} days ago"
            except Exception:
                return str(ts)

        parsed_rows = []
        for item in items:
            row_data = {"Title": "Untitled Bug", "Details": "-", "Status": "New",
                        "Severity": "Low", "Submitted By": "-", "Date": "-"}
            for field in item.get("fields", []):
                col_id = field.get("column_id")
                val = field.get("value")
                txt = field.get("text") or ""
                if col_id == COL_NAME:
                    if txt:
                        row_data["Title"] = txt
                elif col_id == COL_DETAILS:
                    row_data["Details"] = txt
                elif col_id == COL_STATUS:
                    row_data["Status"] = STATUS_MAP.get(val, "New")
                elif col_id == COL_SEVERITY:
                    row_data["Severity"] = SEVERITY_MAP.get(val, "Low")
                elif col_id == COL_SUBMITTED:
                    row_data["Submitted By"] = user_map.get(val, val)
                elif col_id == COL_DATE:
                    row_data["Date"] = time_ago(val)
            parsed_rows.append(row_data)

        return jsonify({
            "title": "Bug Tracker",
            "columns": ["Title", "Details", "Status", "Severity", "Submitted By", "Date"],
            "rows": parsed_rows,
        })
    except Exception as e:
        return jsonify({"error": f"Server Exception: {str(e)}"}), 500


@app.route("/api/slack/summary", methods=["POST"])
def api_slack_summary():
    """Dedicated Slack-focused AI summary (used by generateSlackSummary())."""
    data = request.json or {}
    api_key = data.get("llmApiKey")
    slack_data = data.get("slackData", {})
    jira_project = data.get("jiraProject")
    if not api_key:
        return jsonify({"error": "AI API Key missing."}), 400

    prompt = f"""
    You are an engineering manager analyzing a Slack workspace.

    Channel: #{slack_data.get('channel_label', 'N/A')}
    Total messages: {slack_data.get('total_messages', 0)}
    Active team: {slack_data.get('active_employees', 0)}
    Blockers raised: {len(slack_data.get('blockers_issues', []))}
    Help requests: {len(slack_data.get('help_requests', []))}
    Poor comm-health users: {len(slack_data.get('poor_comm_users', []))}
    After-hours messages: {len(slack_data.get('after_hours_log', []))}
    Total meetings: {slack_data.get('total_meetings', 0)}
    Attendance: {slack_data.get('attendance_pct', 0)}%
    Linked Jira project: {jira_project or 'none'}

    Write a concise workspace health briefing in Markdown with sections:
    ### Communication Overview
    ### Risks & Blockers
    ### Engagement Signals
    ### Recommended Actions
    """
    try:
        res = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent?key={api_key}",
            json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=60,
        )
        rj = res.json()
        if "error" in rj:
            return jsonify({"error": rj["error"].get("message")}), 400
        if "candidates" not in rj:
            return jsonify({"error": "Invalid AI response."}), 500
        return jsonify({"report": rj["candidates"][0]["content"]["parts"][0]["text"]})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ==========================================
# AI EMPLOYEE & TEAM INSIGHTS
# ==========================================
@app.route("/api/employee-progress", methods=["POST"])
def employee_progress():
    """
    Unified cross-platform employee review.

    Accepts metrics from ALL connected platforms at once and asks the AI
    to evaluate the person holistically rather than per-source.

    Request JSON:
      {
        "llmApiKey": "...",
        "name": "Jane Doe",                       # optional display name
        "commits": 42, "prs": 6, "reviews": 4,
        "issues_resolved": 3, "pr_turnaround_days": 2.1,
        "tasks": 18, "done": 12, "in_progress": 3,
        "blocked": 1, "overdue": 2, "bugs": 5,
        "story_points": 34, "sp_done": 22,
        "slack_messages": 88, "slack_blockers": 2,
        "slack_help_requests": 3, "slack_after_hours": 5,
        "slack_mentions_unanswered": 1,
        "sources": {"jira": true, "github": true, "slack": true},
        "criteria": { ...companyCriteria... }
      }
    """
    data = request.json or {}
    api_key = data.get("llmApiKey")
    name = (data.get("name") or "This team member").strip()

    # ---- GitHub ----
    commits         = int(data.get("commits", 0))
    prs             = int(data.get("prs", 0))
    reviews         = int(data.get("reviews", 0))
    issues_resolved = int(data.get("issues_resolved", 0))
    pr_turnaround   = float(data.get("pr_turnaround_days", 0) or 0)

    # ---- Jira ----
    tasks         = int(data.get("tasks", 0))
    done          = int(data.get("done", 0))
    in_progress   = int(data.get("in_progress", 0))
    blocked       = int(data.get("blocked", 0))
    overdue       = int(data.get("overdue", 0))
    bugs          = int(data.get("bugs", 0))
    story_points  = int(data.get("story_points", 0))
    sp_done       = int(data.get("sp_done", 0))

    # ---- Slack ----
    slack_messages     = int(data.get("slack_messages", 0))
    slack_blockers     = int(data.get("slack_blockers", 0))
    slack_help         = int(data.get("slack_help_requests", 0))
    slack_after_hours  = int(data.get("slack_after_hours", 0))
    slack_unanswered   = int(data.get("slack_mentions_unanswered", 0))

    sources  = data.get("sources") or {}
    criteria = data.get("criteria", {}) or {}

    # ---- Criteria checks (informational, not gating) ----
    checks = []
    if sources.get("github"):
        checks.append({"platform": "GitHub", "name": "Commits",
                       "required": criteria.get("min_commits", 15), "actual": commits,
                       "passed": commits >= criteria.get("min_commits", 15)})
        checks.append({"platform": "GitHub", "name": "Pull Requests",
                       "required": criteria.get("min_prs", 3), "actual": prs,
                       "passed": prs >= criteria.get("min_prs", 3)})
        checks.append({"platform": "GitHub", "name": "Code Reviews",
                       "required": criteria.get("min_reviews", 2), "actual": reviews,
                       "passed": reviews >= criteria.get("min_reviews", 2)})
    if sources.get("jira"):
        checks.append({"platform": "Jira", "name": "Tasks Assigned",
                       "required": criteria.get("min_tasks", 5), "actual": tasks,
                       "passed": tasks >= criteria.get("min_tasks", 5)})
        checks.append({"platform": "Jira", "name": "Tasks Completed",
                       "required": criteria.get("min_tasks", 5), "actual": done,
                       "passed": done >= criteria.get("min_tasks", 5)})
        checks.append({"platform": "Jira", "name": "Story Points",
                       "required": criteria.get("min_story_points", 10), "actual": story_points,
                       "passed": story_points >= criteria.get("min_story_points", 10)})
        checks.append({"platform": "Jira", "name": "Bugs Fixed",
                       "required": criteria.get("min_bugs", 1), "actual": bugs,
                       "passed": bugs >= criteria.get("min_bugs", 1)})
        checks.append({"platform": "Jira", "name": "Blocked Tasks (max)",
                       "required": criteria.get("max_blocked", 2), "actual": blocked,
                       "passed": blocked <= criteria.get("max_blocked", 2), "rule": "max"})
        checks.append({"platform": "Jira", "name": "Overdue Tasks (max)",
                       "required": criteria.get("max_overdue", 1), "actual": overdue,
                       "passed": overdue <= criteria.get("max_overdue", 1), "rule": "max"})
    if sources.get("slack"):
        checks.append({"platform": "Slack", "name": "Messages Sent",
                       "required": criteria.get("min_slack", 5), "actual": slack_messages,
                       "passed": slack_messages >= criteria.get("min_slack", 5)})
        checks.append({"platform": "Slack", "name": "Unanswered Mentions (max)",
                       "required": criteria.get("mention_threshold", 2),
                       "actual": slack_unanswered,
                       "passed": slack_unanswered <= criteria.get("mention_threshold", 2),
                       "rule": "max"})
        checks.append({"platform": "Slack", "name": "After-Hours Messages",
                       "required": 5, "actual": slack_after_hours,
                       "passed": slack_after_hours <= 5, "rule": "max"})

    # A rough signal for the UI badge — the AI gets final say in the report
    passed_count = sum(1 for c in checks if c["passed"])
    total_checks = len(checks) or 1
    pass_rate    = passed_count / total_checks

    if sources.get("jira") and tasks > 0:
        completion = done / tasks
        risk_ratio = (overdue * 0.4) + (blocked * 0.3) + ((1 - completion) * 0.3)
    else:
        risk_ratio = 0.3 if pass_rate >= 0.6 else 0.6

    if risk_ratio >= 0.6 or pass_rate < 0.4:
        verdict = "At Risk"
    elif risk_ratio >= 0.3 or pass_rate < 0.7:
        verdict = "On Track"
    else:
        verdict = "High Performer"

    if not api_key:
        return jsonify({
            "verdict": verdict,
            "report": "AI API Key missing. Configure it in setup to get the full cross-platform review."
        })

    # ---- Build the holistic prompt ----
    active_platforms = [p.title() for p, on in sources.items() if on]
    platform_line = ", ".join(active_platforms) if active_platforms else "no platforms"

    metrics_lines = []
    if sources.get("github"):
        metrics_lines.append(
            f"GitHub — commits: {commits}, PRs: {prs}, code reviews: {reviews}, "
            f"issues resolved: {issues_resolved}, avg PR turnaround: {pr_turnaround} days"
        )
    if sources.get("jira"):
        metrics_lines.append(
            f"Jira — tasks assigned: {tasks}, completed: {done}, in-progress: {in_progress}, "
            f"blocked: {blocked}, overdue: {overdue}, bugs fixed: {bugs}, "
            f"story points assigned: {story_points}, story points completed: {sp_done}"
        )
    if sources.get("slack"):
        metrics_lines.append(
            f"Slack — messages sent: {slack_messages}, blockers raised: {slack_blockers}, "
            f"help requests: {slack_help}, after-hours messages: {slack_after_hours}, "
            f"unanswered mentions: {slack_unanswered}"
        )
    metrics_block = "\n".join(metrics_lines) if metrics_lines else "No metrics provided."

    checks_block = "\n".join(
        f"- [{c['platform']}] {c['name']}: actual={c['actual']} "
        f"required={'<=' if c.get('rule') == 'max' else '>='}{c['required']} "
        f"→ {'PASS' if c['passed'] else 'FAIL'}"
        for c in checks
    ) or "No criteria checks available."

    strictness = (criteria.get("strictness") or "balanced").lower()
    tone = {
        "lenient":  "Be encouraging. Highlight strengths first; frame weaknesses as growth areas.",
        "balanced": "Be fair and factual. Balance positives against areas for improvement.",
        "strict":   "Be direct and demanding. Hold the employee to a high bar and call out gaps plainly.",
    }.get(strictness, "Be fair and factual.")

    prompt = f"""You are an Engineering Director reviewing the overall performance of "{name}".

The employee's activity is spread across {platform_line}. Evaluate them HOLISTICALLY — 
do NOT judge them on a single platform in isolation. Weight contributions across all 
available signals: code output, task delivery, collaboration, and communication health.

METRICS BY PLATFORM
{metrics_block}

CRITERIA CHECKS (informational — a failed check is a signal, not a verdict)
{checks_block}

TONE: {tone}

Write the review in Markdown with these exact sections:

### Overall Verdict
A one-paragraph holistic judgment. Lead with a single-sentence headline like 
"Strong, consistent contributor" or "Slipping on delivery, strong on collaboration."

### Cross-Platform Strengths
Bullet points highlighting where the employee clearly shines, referencing specific numbers 
across platforms. Call out cross-platform wins (e.g. high tasks completed AND high commits AND active chat).

### Areas for Improvement
Bullet points on the weakest signals, again with numbers. Distinguish between 
"failed criteria" (objective) and "soft concerns" (e.g. after-hours activity suggesting burnout).

### Collaboration & Communication
Separate short paragraph on Slack signals, plus how they correlate with Jira/GitHub activity. 
Example: are they quietly productive (high commits, low chat) or constantly blocked (low output, high blockers)?

### Risk Assessment
A short paragraph on burnout, disengagement, or overload risk. Reference after-hours messages, 
overdue tasks, unresolved blockers, and completion ratio.

### Recommended Actions
3–5 concrete next steps for the manager — 1:1 talking points, workload adjustments, 
praise to broadcast, or pairing assignments. Be specific to the numbers above.

Do not invent metrics that weren't provided. If a platform has no data, treat it as "not linked" 
and don't speculate about it."""

    try:
        res = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent?key={api_key}",
            json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=90,
        )
        rj = res.json()
        if "error" in rj:
            return jsonify({"error": f"API Error: {rj['error'].get('message')}"}), 400
        if "candidates" not in rj:
            return jsonify({"error": "Invalid AI response."}), 500
        return jsonify({
            "verdict": verdict,
            "report": rj["candidates"][0]["content"]["parts"][0]["text"],
            "checks": checks,
        })
    except Exception as e:
        return jsonify({"error": f"Server Error: {str(e)}"}), 500

@app.route("/api/team-insights", methods=["POST"])
def team_insights():
    data = request.json or {}
    api_key = data.get("llmApiKey")
    if not api_key:
        return jsonify({"error": "AI API Key missing."}), 400

    gh_data = data.get("ghData", {})
    jira_data = data.get("jiraData", {})
    slack_data = data.get("slackData", {})

    gh_context = (
        f"GitHub: {sum(c.get('Commits', 0) for c in gh_data.get('contributors', []))} commits."
        if gh_data else "No GitHub data."
    )
    jira_context = (
        f"Jira: {jira_data.get('total_tasks', 0)} tasks, "
        f"{jira_data.get('status_counts', {}).get('Blocked', 0)} blocked."
        if jira_data else "No Jira data."
    )
    slack_context = (
        f"Slack: {slack_data.get('total_messages', 0)} messages, "
        f"{len(slack_data.get('blockers_issues', []))} blockers."
        if slack_data else "No Slack data."
    )

    prompt = (
        f"Analyze team health:\n{gh_context}\n{jira_context}\n{slack_context}\n\n"
        f"Provide: 1. Team Health Score (1-10) 2. Burnout/Ghost Anomalies "
        f"3. Actionable Recommendations. Format as Markdown."
    )
    try:
        res = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent?key={api_key}",
            json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=60,
        )
        rj = res.json()
        if "error" in rj:
            return jsonify({"error": f"API Error: {rj['error'].get('message')}"}), 400
        if "candidates" not in rj:
            return jsonify({"error": "Invalid AI response."}), 500
        return jsonify({"report": rj["candidates"][0]["content"]["parts"][0]["text"]})
    except Exception as e:
        return jsonify({"error": f"Server Error: {str(e)}"}), 500


# ==========================================
# TEAM PULSE — MERGED CROSS-PLATFORM ENDPOINT
# ==========================================
@app.route("/api/team-pulse/merged", methods=["POST"])
def api_team_pulse_merged():
    """
    One-shot merge endpoint.

    Input JSON:
        {
          "jiraEmail": "...", "jiraToken": "...", "jiraDomain": "...",
          "ghToken": "...",
          "slackToken": "...",
          "project": { "name": "...", "jiraKey": "...", "githubRepo": "...", "slackChannel": "..." },
          "start_date": "YYYY-MM-DD", "end_date": "YYYY-MM-DD"
        }

    Output:
        {
          "project": {...},
          "range": {...},
          "employees": [ { name, jira:{}, github:{}, slack:{}, risk, riskLabel }, ... ],
          "totals": {...},
          "sources_loaded": {"jira": bool, "github": bool, "slack": bool},
          "errors": [...]
        }
    """
    data = request.json or {}
    project = data.get("project") or {}
    if not project or not project.get("name"):
        return jsonify({"error": "Missing project mapping."}), 400

    start_date = data.get("start_date")
    end_date = data.get("end_date")
    all_time = bool(data.get("all_time"))
    if all_time:
        # Jira keeps a bounded lookback (it builds a per-day chart); GitHub/Slack get no date filter.
        start_dt = datetime.now() - timedelta(days=365)
        end_dt = datetime.now()
        start_date = start_dt.strftime('%Y-%m-%d')
        end_date = end_dt.strftime('%Y-%m-%d')
    elif start_date and end_date:
        start_dt = datetime.strptime(start_date, '%Y-%m-%d')
        end_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59, second=59)
    else:
        start_dt = datetime.now() - timedelta(days=14)
        end_dt = datetime.now()
        start_date = start_dt.strftime('%Y-%m-%d')
        end_date = end_dt.strftime('%Y-%m-%d')

    jira_key = project.get("jiraKey")
    github_repo = project.get("githubRepo")
    slack_channel = project.get("slackChannel")

    errors = []
    jira_bundle = None
    gh_bundle = None
    slack_bundle = None

    # ---------------- JIRA ----------------
    if jira_key and data.get("jiraToken"):
        try:
            with app.test_request_context(
                "/api/jira/data", method="POST", json={
                    "jiraEmail": data.get("jiraEmail"),
                    "jiraToken": data.get("jiraToken"),
                    "jiraDomain": data.get("jiraDomain"),
                    "project": jira_key,
                    "start_date": start_date, "end_date": end_date,
                }):
                resp = api_jira_data()
                jira_bundle = resp.get_json() if hasattr(resp, "get_json") else resp[0].get_json()
        except Exception as e:
            errors.append(f"jira: {e}")

    # ---------------- GITHUB ----------------
    if github_repo and data.get("ghToken"):
        try:
            with app.test_request_context(
                "/api/github/data", method="POST", json={
                    "ghToken": data.get("ghToken"),
                    "repo": github_repo,
                    "start_date": None if all_time else start_date,
                    "end_date": None if all_time else end_date,
                }):
                resp = api_github_data()
                gh_bundle = resp.get_json() if hasattr(resp, "get_json") else resp[0].get_json()
        except Exception as e:
            errors.append(f"github: {e}")

    # ---------------- SLACK ----------------
    if slack_channel and data.get("slackToken"):
        try:
            with app.test_request_context(
                "/api/slack/data", method="POST", json={
                    "slackToken": data.get("slackToken"),
                    "channel": slack_channel,
                    "start_date": None if all_time else start_date,
                    "end_date": None if all_time else end_date,
                    "jiraProject": jira_key or "",
                    "jiraEmail": data.get("jiraEmail"),
                    "jiraToken": data.get("jiraToken"),
                    "jiraDomain": data.get("jiraDomain"),
                    "mentionThreshold": 2,
                    "workStart": 9, "workEnd": 17,
                }):
                resp = api_slack_data()
                slack_bundle = resp.get_json() if hasattr(resp, "get_json") else resp[0].get_json()
        except Exception as e:
            errors.append(f"slack: {e}")

    # ---------------- MERGE ----------------
    people = {}

    def get_person(display_name):
        for k, v in people.items():
            if _names_similar(k, display_name):
                return v
        rec = {
            "name": display_name,
            "jira": {"tasks": 0, "done": 0, "in_progress": 0, "blocked": 0, "overdue": 0, "sp": 0},
            "github": {"commits": 0, "prs": 0, "reviews": 0, "issues_resolved": 0},
            "slack": {"messages": 0, "blockers": 0, "help": 0, "after_hours": 0},
        }
        people[display_name] = rec
        return rec

    if jira_bundle and "workload" in jira_bundle:
        for name, s in (jira_bundle["workload"].get("per_employee") or {}).items():
            rec = get_person(name)
            rec["jira"]["tasks"] += s.get("total", 0)
            rec["jira"]["done"] += len(s.get("done", []))
            rec["jira"]["in_progress"] += len(s.get("inprogress", []))
            rec["jira"]["blocked"] += len(s.get("blocked", []))
            rec["jira"]["overdue"] += s.get("overdue", 0)
            rec["jira"]["sp"] += s.get("story_points", 0)

    if gh_bundle and "contributors" in gh_bundle:
        for c in gh_bundle["contributors"]:
            rec = get_person(c.get("User", "unknown"))
            rec["github"]["commits"] += c.get("Commits", 0)
            rec["github"]["prs"] += c.get("PRs", 0)
            rec["github"]["reviews"] += c.get("Reviews", 0)
            rec["github"]["issues_resolved"] += c.get("IssuesResolved", 0)

    if slack_bundle and "user_stats" in slack_bundle:
        for name, s in slack_bundle["user_stats"].items():
            rec = get_person(name)
            rec["slack"]["messages"] += s.get("messages", 0)
            rec["slack"]["help"] += s.get("help_requests", 0)
            rec["slack"]["blockers"] += s.get("blockers", 0)
        for a in slack_bundle.get("after_hours_log", []):
            rec = get_person(a.get("user", "unknown"))
            rec["slack"]["after_hours"] += 1

    for rec in people.values():
        t = rec["jira"]["tasks"] or 1
        completion = rec["jira"]["done"] / t
        overdue_ratio = rec["jira"]["overdue"] / t
        blocked_ratio = rec["jira"]["blocked"] / t
        risk = overdue_ratio * 40 + blocked_ratio * 30 + (1 - completion) * 20
        if rec["slack"]["messages"] == 0:
            risk += 5
        if rec["github"]["commits"] == 0 and rec["jira"]["tasks"] > 0:
            risk += 5
        rec["risk"] = max(0, min(100, round(risk)))
        rec["riskLabel"] = "At Risk" if rec["risk"] >= 60 else ("Watch" if rec["risk"] >= 30 else "Healthy")

    employees_sorted = sorted(
        people.values(),
        key=lambda r: (r["jira"]["tasks"] + r["github"]["commits"] + r["slack"]["messages"]),
        reverse=True,
    )

    totals = {
        "employees": len(employees_sorted),
        "jira_tasks": sum(r["jira"]["tasks"] for r in employees_sorted),
        "jira_done": sum(r["jira"]["done"] for r in employees_sorted),
        "commits": sum(r["github"]["commits"] for r in employees_sorted),
        "prs": sum(r["github"]["prs"] for r in employees_sorted),
        "slack_messages": sum(r["slack"]["messages"] for r in employees_sorted),
        "blockers": sum(r["jira"]["blocked"] + r["slack"]["blockers"] for r in employees_sorted),
    }

    return jsonify({
        "project": project,
        "range": {"start": start_date, "end": end_date,
                  "days": (end_dt - start_dt).days + 1},
        "employees": employees_sorted,
        "totals": totals,
        "sources_loaded": {
            "jira": bool(jira_bundle and "total_tasks" in (jira_bundle or {})),
            "github": bool(gh_bundle and "contributors" in (gh_bundle or {})),
            "slack": bool(slack_bundle and "user_stats" in (slack_bundle or {})),
        },
        "errors": errors,
    })


# ==========================================
# UNIFIED CROSS-PLATFORM DASHBOARD (advanced)
# ==========================================
@app.route("/api/unified/data", methods=["POST"])
def api_unified_data():
    data = request.json or {}
    start_date = data.get("start_date")
    end_date = data.get("end_date")

    if start_date and end_date:
        start_dt = datetime.strptime(start_date, '%Y-%m-%d')
        end_dt = datetime.strptime(end_date, '%Y-%m-%d').replace(hour=23, minute=59, second=59)
    else:
        start_dt = datetime.now() - timedelta(days=14)
        end_dt = datetime.now()
        start_date = start_dt.strftime('%Y-%m-%d')
        end_date = end_dt.strftime('%Y-%m-%d')

    employees = {}
    timeline = []
    projects = {}

    def emp(name):
        if name not in employees:
            employees[name] = {
                "name": name,
                "github": {"commits": 0, "prs": 0, "reviews": 0, "lines_added": 0,
                           "lines_deleted": 0, "avatar": None, "repos": set()},
                "jira": {"tasks": 0, "done": 0, "in_progress": 0, "blocked": 0,
                         "overdue": 0, "story_points": 0, "sp_done": 0, "bugs": 0},
                "slack": {"messages": 0, "mentions_unanswered": 0, "blockers": 0,
                          "help_requests": 0, "after_hours": 0},
                "timeline": [],
            }
        return employees[name]

    def add_timeline(source, ts, user, action, detail, extra=None):
        entry = {"source": source, "timestamp": ts, "user": user,
                 "action": action, "detail": detail}
        if extra:
            entry.update(extra)
        timeline.append(entry)

    # ---------- GitHub ----------
    gh_token = data.get("ghToken")
    gh_repos = data.get("ghRepos") or []
    if isinstance(gh_repos, str):
        gh_repos = [gh_repos]
    if gh_token and gh_repos:
        headers = {"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"}
        review_budget = [20]  # max review detail calls per request
        for repo in gh_repos:
            try:
                c_res = requests.get(
                    f"https://api.github.com/repos/{repo}/commits?per_page=100&since={start_date}T00:00:00Z",
                    headers=headers, timeout=20).json()
                commits = c_res if isinstance(c_res, list) else []
                for c in commits:
                    if not c.get("author") or not c.get("commit"):
                        continue
                    u = c["author"]["login"]
                    try:
                        cdt = datetime.strptime(c["commit"]["author"]["date"][:19], '%Y-%m-%dT%H:%M:%S')
                    except Exception:
                        continue
                    if cdt > end_dt:
                        continue
                    msg = c["commit"]["message"].split("\n")[0][:100]
                    e = emp(u)
                    e["github"]["commits"] += 1
                    e["github"]["avatar"] = c["author"]["avatar_url"]
                    e["github"]["repos"].add(repo)
                    add_timeline("github", cdt.timestamp(), u, "commit", msg,
                                 {"repo": repo, "sha": c["sha"][:7]})

                pr_res = requests.get(
                    f"https://api.github.com/repos/{repo}/pulls?state=all&per_page=100&sort=updated&direction=desc",
                    headers=headers, timeout=20).json()
                prs = pr_res if isinstance(pr_res, list) else []
                for pr in prs:
                    if not pr.get("user"):
                        continue
                    try:
                        pdt = datetime.strptime(pr["created_at"][:19], '%Y-%m-%dT%H:%M:%S')
                    except Exception:
                        continue
                    if pdt < start_dt or pdt > end_dt:
                        continue
                    u = pr["user"]["login"]
                    e = emp(u)
                    e["github"]["prs"] += 1
                    e["github"]["avatar"] = pr["user"]["avatar_url"]
                    state = "merged" if pr.get("merged_at") else pr.get("state", "open")
                    add_timeline("github", pdt.timestamp(), u, f"PR {state}",
                                 pr["title"][:100], {"repo": repo, "number": pr["number"]})
                    if review_budget[0] > 0:
                        review_budget[0] -= 1
                        try:
                            rv_res = requests.get(
                                f"https://api.github.com/repos/{repo}/pulls/{pr['number']}/reviews",
                                headers=headers, timeout=15)
                            if rv_res.status_code == 200:
                                rv = rv_res.json()
                                if isinstance(rv, list):
                                    for r in rv:
                                        if r.get("user"):
                                            emp(r["user"]["login"])["github"]["reviews"] += 1
                        except Exception:
                            pass
            except Exception:
                continue

    # ---------- Jira ----------
    j_email = data.get("jiraEmail")
    j_token = data.get("jiraToken")
    j_domain = _clean_domain(data.get("jiraDomain"))
    j_projects = data.get("jiraProjects") or []
    if isinstance(j_projects, str):
        j_projects = [j_projects]
    if j_email and j_token and j_domain and j_projects:
        proj_clause = ", ".join(f"'{p}'" for p in j_projects)
        jql = (f"project IN ({proj_clause}) AND updated >= '{start_date}' "
               f"AND updated <= '{end_date} 23:59' ORDER BY updated DESC")
        fields = ["summary", "status", "statusCategory", "assignee", "issuetype",
                  "created", "updated", "resolutiondate", "duedate", "priority",
                  "customfield_10016", "project"]
        try:
            issues = []
            next_token = None
            while True:
                payload = {"jql": jql, "maxResults": 100, "fields": fields}
                if next_token:
                    payload["nextPageToken"] = next_token
                r = jira_request("POST", j_domain, "/rest/api/3/search/jql", j_email, j_token,
                                 json=payload, timeout=30)
                if r.status_code != 200:
                    break
                rj = r.json()
                issues.extend(rj.get("issues", []))
                next_token = rj.get("nextPageToken")
                if not next_token:
                    break

            now = datetime.now()
            for i in issues:
                f = i["fields"]
                assignee = f.get("assignee")
                aname = assignee["displayName"] if assignee else "Unassigned"
                cat = (f.get("status", {}).get("statusCategory", {}) or {}).get("key", "")
                status_name = (f.get("status", {}).get("name") or "").lower()
                is_done = cat == "done" or status_name in ("done", "closed", "resolved",
                                                            "completed", "released")
                is_blocked = "block" in status_name
                is_inprog = "progress" in status_name or "review" in status_name

                sp = f.get("customfield_10016") or 0
                try:
                    sp = float(sp)
                except Exception:
                    sp = 0

                pname = f.get("project", {}).get("name", "Unknown")
                proj = projects.setdefault(pname, {"tasks": 0, "done": 0, "overdue": 0,
                                                    "blocked": 0, "story_points": 0,
                                                    "sp_done": 0})
                proj["tasks"] += 1
                proj["story_points"] += sp
                if is_done:
                    proj["done"] += 1
                    proj["sp_done"] += sp
                if is_blocked:
                    proj["blocked"] += 1

                due = f.get("duedate")
                is_overdue = False
                if due and not is_done:
                    try:
                        if datetime.strptime(due[:10], '%Y-%m-%d') < now:
                            is_overdue = True
                            proj["overdue"] += 1
                    except Exception:
                        pass

                if aname != "Unassigned":
                    e = emp(aname)
                    e["jira"]["tasks"] += 1
                    e["jira"]["story_points"] += sp
                    if is_done:
                        e["jira"]["done"] += 1
                        e["jira"]["sp_done"] += sp
                    if is_inprog:
                        e["jira"]["in_progress"] += 1
                    if is_blocked:
                        e["jira"]["blocked"] += 1
                    if is_overdue:
                        e["jira"]["overdue"] += 1
                    if (f.get("issuetype", {}).get("name", "").lower() == "bug"):
                        e["jira"]["bugs"] += 1

                try:
                    udt = datetime.strptime(f["updated"][:19], '%Y-%m-%dT%H:%M:%S')
                    add_timeline("jira", udt.timestamp(), aname,
                                 f"{f['status']['name']}: {i['key']}",
                                 f["summary"][:100],
                                 {"key": i["key"], "project": pname,
                                  "type": f.get("issuetype", {}).get("name", "Task")})
                except Exception:
                    pass
        except Exception:
            pass

    # ---------- Slack ----------
    s_token = data.get("slackToken")
    s_channel = data.get("slackChannel")
    if s_token and s_channel:
        headers = {"Authorization": f"Bearer {s_token}"}
        try:
            u_res = requests.get("https://slack.com/api/users.list?limit=1000",
                                 headers=headers, timeout=20).json()
            user_map = {}
            if u_res.get("ok"):
                for u in u_res.get("members", []):
                    prof = u.get("profile", {})
                    user_map[u["id"]] = (prof.get("real_name") or prof.get("display_name")
                                         or u.get("name") or u["id"])

            hist = requests.get(
                f"https://slack.com/api/conversations.history?channel={s_channel}"
                f"&oldest={start_dt.timestamp()}&latest={end_dt.timestamp()}&limit=1000",
                headers=headers, timeout=25).json()

            BLOCK_WORDS = ("blocked", "blocker", "stuck", "broken", "error")
            HELP_WORDS = ("help", "anyone know", "how do i", "question", "support")
            mention_map = {}

            if hist.get("ok"):
                for m in hist.get("messages", []):
                    if m.get("subtype") == "channel_join":
                        continue
                    uid = m.get("user")
                    if not uid:
                        continue
                    uname = user_map.get(uid, uid)
                    txt = m.get("text", "") or ""
                    try:
                        ts = float(m.get("ts", 0))
                    except Exception:
                        continue
                    dt_obj = datetime.fromtimestamp(ts, tz=timezone.utc).astimezone()

                    e = emp(uname)
                    e["slack"]["messages"] += 1
                    if dt_obj.hour < 9 or dt_obj.hour >= 18:
                        e["slack"]["after_hours"] += 1
                    low = txt.lower()
                    if any(w in low for w in BLOCK_WORDS):
                        e["slack"]["blockers"] += 1
                    if any(w in low for w in HELP_WORDS):
                        e["slack"]["help_requests"] += 1

                    add_timeline("slack", ts, uname, "message",
                                 txt[:120] if txt else "(attachment)")

                    for mid in re.findall(r'<@([A-Z0-9]+)>', txt):
                        mname = user_map.get(mid, mid)
                        mention_map[mname] = mention_map.get(mname, 0) + 1

            for uname, cnt in mention_map.items():
                if uname in employees:
                    employees[uname]["slack"]["mentions_unanswered"] += cnt
        except Exception:
            pass

    # ---------- Post-process ----------
    for e in employees.values():
        e["github"]["repos"] = sorted(e["github"]["repos"])
        e["github"]["total"] = e["github"]["commits"] + e["github"]["prs"] + e["github"]["reviews"]
        e["jira"]["completion_pct"] = round(
            (e["jira"]["done"] / e["jira"]["tasks"]) * 100, 1) if e["jira"]["tasks"] else 0
        e["jira"]["overdue_pct"] = round(
            (e["jira"]["overdue"] / e["jira"]["tasks"]) * 100, 1) if e["jira"]["tasks"] else 0
        e["slack"]["engagement"] = e["slack"]["messages"] + e["slack"]["help_requests"]
        e["sources"] = {
            "github": e["github"]["total"] > 0,
            "jira": e["jira"]["tasks"] > 0,
            "slack": e["slack"]["messages"] > 0,
        }
        e["score"] = round(
            (e["github"]["commits"] * 1.0)
            + (e["github"]["prs"] * 3.0)
            + (e["github"]["reviews"] * 2.0)
            + (e["jira"]["done"] * 2.0)
            + (e["jira"]["story_points"] * 0.5)
            + (e["jira"]["bugs"] * 1.5)
            - (e["jira"]["overdue"] * 2.0)
            - (e["jira"]["blocked"] * 3.0)
            + (e["slack"]["messages"] * 0.1)
            + (e["slack"]["help_requests"] * 0.5),
            1,
        )

    timeline.sort(key=lambda x: x["timestamp"], reverse=True)
    source_counts = {"github": 0, "jira": 0, "slack": 0}
    for t in timeline:
        source_counts[t["source"]] = source_counts.get(t["source"], 0) + 1

    return jsonify({
        "range": {"start": start_date, "end": end_date,
                  "days": (end_dt - start_dt).days + 1},
        "employees": sorted(employees.values(), key=lambda x: x["score"], reverse=True),
        "projects": projects,
        "timeline": timeline[:500],
        "source_counts": source_counts,
        "totals": {
            "employees": len(employees),
            "projects": len(projects),
            "commits": sum(e["github"]["commits"] for e in employees.values()),
            "prs": sum(e["github"]["prs"] for e in employees.values()),
            "reviews": sum(e["github"]["reviews"] for e in employees.values()),
            "jira_tasks": sum(e["jira"]["tasks"] for e in employees.values()),
            "jira_done": sum(e["jira"]["done"] for e in employees.values()),
            "jira_overdue": sum(e["jira"]["overdue"] for e in employees.values()),
            "slack_messages": sum(e["slack"]["messages"] for e in employees.values()),
        },
    })


# ==========================================
# CONNECTION TESTS
# ==========================================
@app.route("/api/test-connections", methods=["POST"])
def api_test_connections():
    """Probe each provided credential set and return per-service status."""
    data = request.json or {}
    results = {}

    email = (data.get("jiraEmail") or "").strip()
    token = (data.get("jiraToken") or "").strip()
    domain = _clean_domain(data.get("jiraDomain") or "")
    if email and token and domain:
        try:
            r = jira_request("GET", domain, "/rest/api/2/myself", email, token, timeout=12)
            if r.status_code == 200:
                me = r.json()
                results["jira"] = {
                    "ok": True,
                    "message": f"Connected as {me.get('displayName') or me.get('emailAddress') or 'user'}",
                }
            else:
                results["jira"] = {"ok": False, "message": f"HTTP {r.status_code}: {r.text[:120]}"}
        except Exception as e:
            results["jira"] = {"ok": False, "message": str(e)[:160]}
    else:
        results["jira"] = {"ok": False, "message": "Credentials not provided"}

    gh_token = (data.get("ghToken") or "").strip()
    if gh_token:
        try:
            r = requests.get(
                "https://api.github.com/user",
                headers={"Authorization": f"Bearer {gh_token}", "Accept": "application/vnd.github+json"},
                timeout=12,
            )
            if r.status_code == 200:
                u = r.json()
                results["github"] = {
                    "ok": True,
                    "message": f"Connected as {u.get('login')} ({u.get('name') or 'no name'})",
                }
            else:
                results["github"] = {"ok": False, "message": f"HTTP {r.status_code}: {r.text[:120]}"}
        except Exception as e:
            results["github"] = {"ok": False, "message": str(e)[:160]}
    else:
        results["github"] = {"ok": False, "message": "Token not provided"}

    slack_token = (data.get("slackToken") or "").strip()
    if slack_token:
        try:
            r = requests.get(
                "https://slack.com/api/auth.test",
                headers={"Authorization": f"Bearer {slack_token}"},
                timeout=12,
            )
            body = r.json()
            if body.get("ok"):
                results["slack"] = {
                    "ok": True,
                    "message": f"Connected as {body.get('user')} on {body.get('team')}",
                }
            else:
                results["slack"] = {"ok": False, "message": body.get("error", "auth.test failed")}
        except Exception as e:
            results["slack"] = {"ok": False, "message": str(e)[:160]}
    else:
        results["slack"] = {"ok": False, "message": "Token not provided"}

    cu_token = (data.get("clickupToken") or "").strip()
    if cu_token:
        try:
            body = _clickup_get(cu_token, "team")
            user = body.get("user") or {}
            who = user.get("username") or user.get("email") or "unknown user"
            results["clickup"] = {
                "ok": True,
                "message": f"Connected as {who} · {len(body.get('teams', []))} workspace(s)",
            }
        except ClickUpError as e:
            results["clickup"] = {"ok": False, "message": str(e)[:160]}
    else:
        results["clickup"] = {"ok": False, "message": "Token not provided"}

    llm_key = (data.get("llmApiKey") or "").strip()
    if llm_key:
        try:
            r = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent?key={llm_key}",
                json={"contents": [{"parts": [{"text": "Reply with OK only."}]}]},
                timeout=20,
            )
            rj = r.json()
            if r.status_code == 200 and "candidates" in rj:
                results["llm"] = {"ok": True, "message": "Gemini 2.0 Flash reachable"}
            else:
                err = (rj.get("error") or {}).get("message") or r.text[:120]
                results["llm"] = {"ok": False, "message": err}
        except Exception as e:
            results["llm"] = {"ok": False, "message": str(e)[:160]}
    else:
        results["llm"] = {"ok": False, "message": "API key not provided"}

    any_ok = any(v.get("ok") for v in results.values())
    if any_ok:
        session["authenticated"] = True
    return jsonify({"results": results, "any_ok": any_ok})


# ==========================================
# CLICKUP
# ==========================================
CLICKUP_BASE = "https://api.clickup.com/api/v2"
CU_MAX_LISTS = 80
CU_MAX_TASKS = 6000
CU_STALE_DAYS = 7


class ClickUpError(Exception):
    """A ClickUp API call could not be completed."""


CLICKUP_V3 = "https://api.clickup.com/api/v3"


def _clickup_get(token: str, path: str, params: dict = None, base: str = None) -> dict:
    """GET one ClickUp endpoint (v2 by default), backing off on the 100 requests/min limit."""
    headers = {"Authorization": token}
    backoff = 2.0
    for _ in range(4):
        try:
            res = requests.get(f"{base or CLICKUP_BASE}/{path}", headers=headers,
                               params=params or {}, timeout=30)
        except requests.exceptions.RequestException as e:
            raise ClickUpError(f"Network error contacting ClickUp: {e}")
        if res.status_code == 429:
            time.sleep(backoff)
            backoff *= 2
            continue
        if res.status_code == 401:
            raise ClickUpError("ClickUp auth failed (401). Check your Personal API token.")
        if res.status_code == 403:
            raise ClickUpError(f"ClickUp forbidden (403) on {path}. This token cannot see that object.")
        if res.status_code != 200:
            raise ClickUpError(f"ClickUp returned {res.status_code}: {res.text[:200]}")
        try:
            return res.json()
        except ValueError:
            raise ClickUpError(f"ClickUp returned a non-JSON body for {path}")
    raise ClickUpError("ClickUp rate limit (100 requests/min) is saturated. Wait a minute and retry.")


def _clickup_teams(token: str) -> list:
    """Workspaces are called "teams" in ClickUp API v2."""
    body = _clickup_get(token, "team")
    return [{"id": str(t.get("id")), "name": t.get("name") or "Untitled workspace"}
            for t in body.get("teams", [])]


def _clickup_spaces(token: str, workspace_id: str) -> list:
    body = _clickup_get(token, f"team/{workspace_id}/space", {"archived": "false"})
    return [{"id": str(s.get("id")), "name": s.get("name") or "Untitled space"}
            for s in body.get("spaces", [])]


def _clickup_space_lists(token: str, space_id: str) -> list:
    """Every live list in a space: lists inside folders, plus folderless lists."""
    folders = _clickup_get(token, f"space/{space_id}/folder", {"archived": "false"}).get("folders", [])
    folder_ids = [str(f.get("id")) for f in folders if f.get("id")]

    def lists_in_folder(folder_id):
        body = _clickup_get(token, f"folder/{folder_id}/list", {"archived": "false"})
        return folder_id, body.get("lists", [])

    collected = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        for folder_id, sub in pool.map(lists_in_folder, folder_ids):
            for lst in sub:
                collected.append({"id": str(lst.get("id")),
                                  "name": lst.get("name") or "Untitled list",
                                  "folder": lst.get("folder", {}).get("name", "")})

    folderless = _clickup_get(token, f"space/{space_id}/list", {"archived": "false"}).get("lists", [])
    for lst in folderless:
        collected.append({"id": str(lst.get("id")),
                          "name": lst.get("name") or "Untitled list",
                          "folder": ""})
    return collected


def _clickup_list_tasks(token: str, list_id: str, include_closed: bool = True,
                        include_subtasks: bool = True) -> list:
    tasks, page = [], 0
    while len(tasks) < CU_MAX_TASKS:
        body = _clickup_get(token, f"list/{list_id}/task", {
            "page": page,
            "include_closed": "true" if include_closed else "false",
            "subtasks": "true" if include_subtasks else "false",
        })
        batch = body.get("tasks", [])
        tasks.extend(batch)
        if body.get("last_page") or not batch:
            break
        page += 1
    return tasks


def _cu_ts(value):
    """ClickUp timestamps are epoch milliseconds, with 0 meaning unset."""
    if not value:
        return None
    try:
        ms = int(value)
        if ms <= 0:
            return None
        return datetime.fromtimestamp(ms / 1000, timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _cu_normalize_task(task: dict, list_name: str, project: str = None) -> dict:
    status = task.get("status") or {}
    priority = task.get("priority") or {}
    return {
        "id": str(task.get("id")),
        "name": task.get("name") or "Untitled task",
        "url": task.get("url") or "",
        "list": list_name,
        "project": project or list_name,
        "status": status.get("status") or "Unknown",
        "status_type": status.get("type") or "in_progress",
        "status_color": status.get("color") or "#94a3b8",
        "priority": priority.get("priority") or "No priority",
        "priority_color": priority.get("color") or "#94a3b8",
        "assignees": [{"id": str(a.get("id")), "name": a.get("name") or a.get("username") or "Unnamed"}
                      for a in task.get("assignees", []) or []],
        "created_at": _cu_ts(task.get("date_created")),
        "updated_at": _cu_ts(task.get("date_updated")),
        "closed_at": _cu_ts(task.get("date_closed")),
        "due_date": _cu_ts(task.get("due_date")),
        "time_estimate_ms": task.get("time_estimate") or 0,
        "time_spent_ms": task.get("time_spent") or 0,
        "tags": [t.get("name", "") for t in task.get("tags", []) or []],
    }


def _cu_is_done(task: dict) -> bool:
    return task["status_type"] in ("complete", "closed") or task["closed_at"] is not None


def _cu_is_blocked(task: dict) -> bool:
    return "block" in " ".join([task["status"], *task["tags"]]).lower()


def _cu_hours(ms) -> float:
    return round((ms or 0) / 3600000, 1)


def _cu_burst(tasks: list, key: str, color_key: str) -> list:
    """Count tasks by a ClickUp object field, keeping the API's own colour."""
    buckets = {}
    for t in tasks:
        label = t[key]
        entry = buckets.setdefault(label, {"name": label, "count": 0, "color": t[color_key]})
        entry["count"] += 1
    ordered = sorted(buckets.values(), key=lambda e: e["count"], reverse=True)
    return ordered


def _cu_series(tasks: list, window_start: datetime, now: datetime) -> dict:
    span_days = max((now - window_start).days, 1)
    step = 1 if span_days <= 60 else 7
    buckets = []
    cursor = datetime(window_start.year, window_start.month, window_start.day, tzinfo=timezone.utc)
    while cursor < now:
        buckets.append(cursor)
        cursor += timedelta(days=step)

    labels, created_counts, closed_counts, remaining = [], [], [], []
    for start in buckets:
        end = start + timedelta(days=step)
        labels.append(start.strftime("%Y-%m-%d"))
        created_counts.append(sum(1 for t in tasks if t["created_at"] and start <= t["created_at"] < end))
        closed_counts.append(sum(1 for t in tasks if t["closed_at"] and start <= t["closed_at"] < end))
        remaining.append(sum(
            1 for t in tasks
            if t["created_at"] and t["created_at"] < end
            and (t["closed_at"] is None or t["closed_at"] >= end)
        ))
    return {"labels": labels, "granularity_days": step,
            "created": created_counts, "completed": closed_counts, "open_at_period_end": remaining}


def _cu_members(tasks: list, in_range: list, now: datetime) -> list:
    rows = {}

    def row_for(person: dict) -> dict:
        return rows.setdefault(person["id"], {
            "id": person["id"], "name": person["name"], "created": 0, "completed": 0,
            "cycle_days": [], "time_spent_ms": 0, "open_now": 0, "overdue_now": 0, "blocked_now": 0,
        })

    unassigned = {"id": "unassigned", "name": "Unassigned"}

    for t in in_range:
        for person in t["assignees"] or [unassigned]:
            row = row_for(person)
            row["created"] += 1
            if _cu_is_done(t):
                row["completed"] += 1
                if t["created_at"] and t["closed_at"]:
                    row["cycle_days"].append((t["closed_at"] - t["created_at"]).total_seconds() / 86400)

    for t in tasks:
        is_open = not _cu_is_done(t)
        is_overdue = is_open and t["due_date"] is not None and t["due_date"] < now
        is_blocked = is_open and _cu_is_blocked(t)
        for person in t["assignees"] or [unassigned]:
            row = row_for(person)
            row["time_spent_ms"] += t["time_spent_ms"]
            if is_open:
                row["open_now"] += 1
                if is_overdue:
                    row["overdue_now"] += 1
                if is_blocked:
                    row["blocked_now"] += 1

    out = []
    for row in rows.values():
        cycles = row.pop("cycle_days")
        row["avg_cycle_days"] = round(sum(cycles) / len(cycles), 1) if cycles else None
        row["time_spent_hours"] = _cu_hours(row.pop("time_spent_ms"))
        row["completion_rate"] = round(row["completed"] / row["created"] * 100, 1) if row["created"] else 0
        out.append(row)
    return sorted(out, key=lambda r: (r["completed"], r["created"]), reverse=True)


def _cu_at_risk(tasks: list, now: datetime) -> list:
    risky = []
    for t in tasks:
        if _cu_is_done(t):
            continue
        reasons = []
        if t["due_date"] and t["due_date"] < now:
            days_late = (now - t["due_date"]).days
            reasons.append(f"Overdue by {days_late}d")
        if _cu_is_blocked(t):
            reasons.append("Blocked")
        if not reasons and t["updated_at"] and (now - t["updated_at"]).days >= CU_STALE_DAYS:
            reasons.append(f"No update for {(now - t['updated_at']).days}d")
        if not reasons:
            continue
        risky.append({
            "id": t["id"], "name": t["name"], "url": t["url"], "list": t["list"], "project": t["project"],
            "status": t["status"], "priority": t["priority"],
            "assignees": ", ".join(a["name"] for a in t["assignees"]) or "Unassigned",
            "due_date": t["due_date"].strftime("%Y-%m-%d") if t["due_date"] else None,
            "reasons": reasons,
        })
    risky.sort(key=lambda r: (0 if "Overdue" in r["reasons"][0] else 1, r["due_date"] or "9999"))
    return risky[:150]


def _cu_project_rows(tasks: list, now: datetime) -> list:
    """Per-project rollup. A project is a ClickUp Folder; a list outside any folder is its own project."""
    projects = {}
    for t in tasks:
        row = projects.setdefault(t["project"], {
            "name": t["project"], "lists": set(), "total": 0, "open": 0, "completed": 0,
            "overdue": 0, "blocked": 0, "stale": 0, "unassigned": 0,
            "time_spent_ms": 0, "time_estimate_ms": 0, "people": set(), "last_activity": None,
        })
        row["lists"].add(t["list"])
        row["total"] += 1
        row["time_spent_ms"] += t["time_spent_ms"]
        row["time_estimate_ms"] += t["time_estimate_ms"]
        for a in t["assignees"]:
            row["people"].add(a["name"])
        if t["updated_at"] and (row["last_activity"] is None or t["updated_at"] > row["last_activity"]):
            row["last_activity"] = t["updated_at"]
        if _cu_is_done(t):
            row["completed"] += 1
            continue
        row["open"] += 1
        if t["due_date"] and t["due_date"] < now:
            row["overdue"] += 1
        if _cu_is_blocked(t):
            row["blocked"] += 1
        if t["updated_at"] and (now - t["updated_at"]).days >= CU_STALE_DAYS:
            row["stale"] += 1
        if not t["assignees"]:
            row["unassigned"] += 1
    out = []
    for row in projects.values():
        row["lists"] = len(row["lists"])
        row["members"] = len(row.pop("people"))
        row["completion_rate"] = round(row["completed"] / row["total"] * 100, 1) if row["total"] else 0
        row["time_spent_hours"] = _cu_hours(row.pop("time_spent_ms"))
        row["time_estimated_hours"] = _cu_hours(row.pop("time_estimate_ms"))
        row["last_activity"] = _cu_day(row["last_activity"])
        out.append(row)
    return sorted(out, key=lambda r: (r["open"], r["total"]), reverse=True)


# Short-lived cache so switching project / date range does not re-hit ClickUp's
# 100 requests/min limit. "Refresh Now" and live refresh bypass it (force=true).
CU_CACHE_TTL = 45
_CU_CACHE = {}
_CU_CACHE_LOCK = threading.Lock()


def _cu_cache_key(token: str, space_id: str, include_closed: bool, include_subtasks: bool) -> str:
    raw = f"{token}|{space_id}|{include_closed}|{include_subtasks}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _cu_cache_get(key: str):
    with _CU_CACHE_LOCK:
        entry = _CU_CACHE.get(key)
        if entry and time.time() - entry["stored"] <= CU_CACHE_TTL:
            return entry
        _CU_CACHE.pop(key, None)
    return None


def _cu_cache_put(key: str, entry: dict) -> None:
    entry["stored"] = time.time()
    with _CU_CACHE_LOCK:
        for k in [k for k, v in _CU_CACHE.items() if time.time() - v["stored"] > CU_CACHE_TTL]:
            del _CU_CACHE[k]
        while len(_CU_CACHE) >= 20:
            _CU_CACHE.pop(next(iter(_CU_CACHE)))
        _CU_CACHE[key] = entry


def _cu_day(value):
    return value.strftime("%Y-%m-%d") if value else None


def _cu_task_rows(tasks: list, limit: int = 2000) -> list:
    """Every task the dashboard counted, newest activity first, so numbers can be verified."""
    ordered = sorted(tasks, key=lambda t: t["updated_at"] or datetime.min.replace(tzinfo=timezone.utc),
                     reverse=True)
    return [{
        "id": t["id"], "name": t["name"], "url": t["url"], "list": t["list"], "project": t["project"],
        "status": t["status"], "status_color": t["status_color"], "done": _cu_is_done(t),
        "priority": t["priority"],
        "assignees": ", ".join(a["name"] for a in t["assignees"]) or "Unassigned",
        "created": _cu_day(t["created_at"]), "updated": _cu_day(t["updated_at"]),
        "due": _cu_day(t["due_date"]), "closed": _cu_day(t["closed_at"]),
    } for t in ordered[:limit]]


def _cu_metrics(tasks: list, now: datetime, range_start: datetime) -> dict:
    in_range = [t for t in tasks if not range_start
                or (t["created_at"] and t["created_at"] >= range_start)
                or (t["closed_at"] and t["closed_at"] >= range_start)
                or (t["updated_at"] and t["updated_at"] >= range_start)]
    open_tasks = [t for t in tasks if not _cu_is_done(t)]
    overdue = [t for t in open_tasks if t["due_date"] and t["due_date"] < now]
    blocked = [t for t in open_tasks if _cu_is_blocked(t)]
    stale = [t for t in open_tasks if t["updated_at"] and (now - t["updated_at"]).days >= CU_STALE_DAYS]
    closed = [t for t in in_range if _cu_is_done(t)]
    created = [t for t in in_range if t["created_at"] and (not range_start or t["created_at"] >= range_start)]

    cycles = [(t["closed_at"] - t["created_at"]).total_seconds() / 86400
              for t in closed if t["created_at"] and t["closed_at"]]
    window_start = range_start or (min((t["created_at"] for t in tasks if t["created_at"]), default=now - timedelta(days=30)))

    by_list = {}
    for t in tasks:
        entry = by_list.setdefault(t["list"], {"name": t["list"], "total": 0, "open": 0, "time_spent_hours": 0.0})
        entry["total"] += 1
        entry["time_spent_hours"] += (t["time_spent_ms"] or 0) / 3600000
        if not _cu_is_done(t):
            entry["open"] += 1
    lists_out = []
    for entry in by_list.values():
        entry["time_spent_hours"] = round(entry["time_spent_hours"], 1)
        entry["completion_rate"] = round((entry["total"] - entry["open"]) / entry["total"] * 100, 1) if entry["total"] else 0
        lists_out.append(entry)
    lists_out.sort(key=lambda e: e["total"], reverse=True)

    return {
        "kpis": {
            "total_tasks": len(tasks),
            "open_tasks": len(open_tasks),
            "completed_tasks": sum(1 for t in tasks if _cu_is_done(t)),
            "created_in_range": len(created),
            "completed_in_range": len(closed),
            "overdue": len(overdue),
            "blocked": len(blocked),
            "stale": len(stale),
            "unassigned": sum(1 for t in open_tasks if not t["assignees"]),
            "completion_rate": round(sum(1 for t in tasks if _cu_is_done(t)) / len(tasks) * 100, 1) if tasks else 0,
            "avg_cycle_days": round(sum(cycles) / len(cycles), 1) if cycles else None,
            "time_spent_hours": _cu_hours(sum(t["time_spent_ms"] for t in tasks)),
            "time_estimated_hours": _cu_hours(sum(t["time_estimate_ms"] for t in tasks)),
        },
        "status_breakdown": _cu_burst(tasks, "status", "status_color"),
        "priority_breakdown": _cu_burst(tasks, "priority", "priority_color"),
        "series": _cu_series(in_range, window_start, now),
        "members": _cu_members(tasks, in_range, now),
        "lists": lists_out[:40],
        "at_risk": _cu_at_risk(tasks, now),
    }


@app.after_request
def _clickup_no_store(response):
    """ClickUp data must always be live: forbid browser/proxy caching."""
    if request.path.startswith("/api/clickup/"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


# ==========================================
# CLICKUP INTEGRATION  (MISSING — add this)
# ==========================================
@app.route("/api/clickup/workspaces", methods=["POST"])
def api_clickup_workspaces():
    data = request.json or {}
    token = (data.get("clickupToken") or "").strip()
    if not token:
        return jsonify({"error": "Missing ClickUp token"}), 400
    try:
        res = requests.get("https://api.clickup.com/api/v2/team",
                           headers={"Authorization": token}, timeout=15)
        if res.status_code != 200:
            return jsonify({"error": f"ClickUp auth failed ({res.status_code}): {res.text[:200]}"}), 401
        teams = res.json().get("teams", [])
        return jsonify({"workspaces": [{"id": t["id"], "name": t["name"]} for t in teams]})
    except Exception as e:
        return jsonify({"error": f"ClickUp request failed: {e}"}), 500


@app.route("/api/clickup/spaces", methods=["POST"])
def api_clickup_spaces():
    data = request.json or {}
    token = (data.get("clickupToken") or "").strip()
    workspace = str(data.get("workspace") or "").strip()
    if not token or not workspace:
        return jsonify({"error": "Missing token or workspace"}), 400
    try:
        res = requests.get(f"https://api.clickup.com/api/v2/team/{workspace}/space?archived=false",
                           headers={"Authorization": token}, timeout=15)
        if res.status_code != 200:
            return jsonify({"error": f"ClickUp returned {res.status_code}: {res.text[:200]}"}), 400
        spaces = res.json().get("spaces", [])
        return jsonify({"spaces": [{"id": s["id"], "name": s["name"]} for s in spaces]})
    except Exception as e:
        return jsonify({"error": f"ClickUp request failed: {e}"}), 500


@app.route("/api/clickup/projects", methods=["POST"])
def api_clickup_projects():
    """Lists folders + folderless lists for a space (used by the mapping UI dropdown)."""
    data = request.json or {}
    token = (data.get("clickupToken") or "").strip()
    space = str(data.get("space") or "").strip()
    if not token or not space:
        return jsonify({"error": "Missing token or space"}), 400
    out = []
    try:
        res = requests.get(f"https://api.clickup.com/api/v2/space/{space}/folder?archived=false",
                           headers={"Authorization": token}, timeout=15)
        if res.status_code == 200:
            for f in res.json().get("folders", []):
                out.append({"id": f["id"], "name": f["name"], "type": "folder"})
        # Folderless lists
        res2 = requests.get(f"https://api.clickup.com/api/v2/space/{space}/list?archived=false",
                            headers={"Authorization": token}, timeout=15)
        if res2.status_code == 200:
            for l in res2.json().get("lists", []):
                out.append({"id": l["id"], "name": l["name"], "type": "list"})
        return jsonify({"projects": out})
    except Exception as e:
        return jsonify({"error": f"ClickUp request failed: {e}"}), 500


@app.route("/api/clickup/data", methods=["POST"])
def api_clickup_data():
    """Aggregate per-member ClickUp task stats for a space (or a single list/folder)."""
    data = request.json or {}
    token = (data.get("clickupToken") or "").strip()
    space = str(data.get("space") or "").strip()
    project = str(data.get("project") or "").strip()  # optional folder/list id
    days = int(data.get("days") or 0)                 # 0 = all time
    if not token or not space:
        return jsonify({"error": "Missing ClickUp token or space"}), 400

    headers = {"Authorization": token}
    # 1) Gather task lists
    list_ids = []
    try:
        if project:
            # Try list first, then folder
            lr = requests.get(f"https://api.clickup.com/api/v2/list/{project}", headers=headers, timeout=15)
            if lr.status_code == 200:
                list_ids.append(project)
            else:
                fr = requests.get(f"https://api.clickup.com/api/v2/folder/{project}/list",
                                  headers=headers, timeout=15)
                if fr.status_code == 200:
                    list_ids = [l["id"] for l in fr.json().get("lists", [])]
        else:
            fr = requests.get(f"https://api.clickup.com/api/v2/space/{space}/folder",
                              headers=headers, timeout=15)
            if fr.status_code == 200:
                for f in fr.json().get("folders", []):
                    for l in f.get("lists", []):
                        list_ids.append(l["id"])
            lr = requests.get(f"https://api.clickup.com/api/v2/space/{space}/list",
                              headers=headers, timeout=15)
            if lr.status_code == 200:
                list_ids += [l["id"] for l in lr.json().get("lists", [])]
    except Exception as e:
        return jsonify({"error": f"ClickUp listing failed: {e}"}), 500

    if not list_ids:
        return jsonify({"error": "No ClickUp lists found in this space."}), 400

    # 2) Aggregate per-assignee stats
    members = {}
    def ensure(mid, name):
        if mid not in members:
            members[mid] = {"id": mid, "name": name or mid, "created": 0, "completed": 0,
                            "open_now": 0, "overdue_now": 0, "blocked_now": 0}
        return members[mid]

    now_ms = int(time.time() * 1000)
    cutoff_ms = now_ms - days * 86400 * 1000 if days else None

    for lid in list_ids:
        try:
            tr = requests.get(f"https://api.clickup.com/api/v2/list/{lid}/task",
                              headers=headers, params={"include_closed": "true", "subtasks": "true"},
                              timeout=20)
            if tr.status_code != 200:
                continue
            for t in tr.json().get("tasks", []):
                created = int(t.get("date_created") or 0)
                if cutoff_ms and created < cutoff_ms:
                    continue
                status_type = ((t.get("status") or {}).get("type") or "").lower()
                done = status_type in ("closed", "done") or bool(t.get("date_closed"))
                overdue = False
                due = t.get("due_date")
                if due and not done:
                    try:
                        if int(due) < now_ms:
                            overdue = True
                    except Exception:
                        pass
                blocked = "block" in ((t.get("status") or {}).get("status") or "").lower()
                for a in (t.get("assignees") or []):
                    m = ensure(str(a.get("id")), a.get("username") or a.get("email"))
                    m["created"] += 1
                    if done:
                        m["completed"] += 1
                    else:
                        m["open_now"] += 1
                        if overdue:
                            m["overdue_now"] += 1
                        if blocked:
                            m["blocked_now"] += 1
        except Exception:
            continue

    return jsonify({"members": list(members.values())})


# ---------- ClickUp Chat (API v3) ----------
CU_CHAT_MAX_CHANNELS = 40
CU_CHAT_MAX_MESSAGES = 500   # per channel
CU_CHAT_RECENT = 60


def _cu_chat_ts(value):
    """Chat timestamps may be epoch ms, epoch seconds or ISO strings. Returns aware UTC datetime or None."""
    if value in (None, "", 0, "0"):
        return None
    try:
        if isinstance(value, (int, float)) or str(value).strip().isdigit():
            n = float(value)
            if n > 1e11:
                n /= 1000.0
            return datetime.fromtimestamp(n, timezone.utc)
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except (ValueError, OSError, OverflowError):
        return None


def _cu_chat_paged(token: str, path: str, params: dict, max_items: int, newer_than=None) -> list:
    """Follow v3 cursor pagination. Messages arrive newest first, so stop once a page is older than the window."""
    items, cursor = [], None
    while len(items) < max_items:
        query = dict(params)
        if cursor:
            query["cursor"] = cursor
        body = _clickup_get(token, path, query, base=CLICKUP_V3)
        batch = body.get("data") or body.get("messages") or body.get("channels") or []
        items.extend(batch)
        cursor = body.get("next_cursor")
        if not cursor or not batch:
            break
        if newer_than is not None:
            stamps = [_cu_chat_ts(m.get("date") or m.get("created_at")) for m in batch]
            stamps = [s for s in stamps if s]
            if stamps and min(stamps) < newer_than:
                break
    return items[:max_items]


@app.route("/api/clickup/chat", methods=["POST"])
def api_clickup_chat():
    """Chat activity for one ClickUp workspace: channels, messages per day, most active people."""
    data = request.json or {}
    token = (data.get("clickupToken") or "").strip()
    workspace = str(data.get("workspace") or "").strip()
    if not token or not workspace:
        return jsonify({"error": "Missing ClickUp token or workspace"}), 400

    days = int(data.get("days") or 0)
    now = datetime.now(timezone.utc)
    range_start = now - timedelta(days=days) if days else None

    try:
        names = {}
        try:
            for t in _clickup_get(token, "team").get("teams", []):
                if str(t.get("id")) == workspace:
                    for m in t.get("members", []):
                        u = m.get("user") or {}
                        if u.get("id") is not None:
                            names[str(u["id"])] = u.get("username") or u.get("email") or f"User {u['id']}"
        except ClickUpError:
            pass

        try:
            channels = _cu_chat_paged(token, f"workspaces/{workspace}/chat/channels",
                                      {"limit": 100}, CU_CHAT_MAX_CHANNELS)
        except ClickUpError as e:
            return jsonify({"error": f"ClickUp Chat is not available for this token or workspace. {e}"}), 400

        truncated_channels = len(channels) >= CU_CHAT_MAX_CHANNELS

        def read(ch):
            cid = str(ch.get("id"))
            try:
                return ch, _cu_chat_paged(token, f"workspaces/{workspace}/chat/channels/{cid}/messages",
                                          {"limit": 100}, CU_CHAT_MAX_MESSAGES, range_start), None
            except ClickUpError as e:
                return ch, [], str(e)

        channel_rows, people, recent, failed = [], {}, [], []
        daily = {}
        total_messages = total_replies = 0
        capped = False
        with ThreadPoolExecutor(max_workers=4) as pool:
            for ch, msgs, err in pool.map(read, channels):
                cname = ch.get("name") or "Direct message"
                if err:
                    failed.append(cname)
                    continue
                if len(msgs) >= CU_CHAT_MAX_MESSAGES:
                    capped = True
                count, speakers, last = 0, set(), None
                for m in msgs:
                    ts = _cu_chat_ts(m.get("date") or m.get("created_at"))
                    if range_start and (ts is None or ts < range_start):
                        continue
                    uid = str(m.get("user_id") or (m.get("user") or {}).get("id") or "")
                    who = names.get(uid) or (m.get("user") or {}).get("username") or (f"User {uid}" if uid else "Unknown")
                    count += 1
                    speakers.add(who)
                    p = people.setdefault(who, {"name": who, "messages": 0, "channels": set(), "replies": 0})
                    p["messages"] += 1
                    p["channels"].add(cname)
                    if m.get("parent_message_id") or m.get("parent_id"):
                        p["replies"] += 1
                        total_replies += 1
                    if ts:
                        key = ts.strftime("%Y-%m-%d")
                        daily[key] = daily.get(key, 0) + 1
                        if last is None or ts > last:
                            last = ts
                    text = re.sub(r"\s+", " ", str(m.get("content") or m.get("text") or "")).strip()
                    recent.append({"ts": ts.timestamp() if ts else 0,
                                   "time": ts.strftime("%b %d, %H:%M") if ts else "",
                                   "channel": cname, "user": who, "text": text[:160]})
                total_messages += count
                channel_rows.append({
                    "id": str(ch.get("id")), "name": cname,
                    "type": str(ch.get("type") or "channel").replace("_", " ").title(),
                    "messages": count, "participants": len(speakers),
                    "last_message": last.strftime("%Y-%m-%d") if last else None,
                })

        channel_rows.sort(key=lambda r: r["messages"], reverse=True)
        people_rows = sorted(({"name": p["name"], "messages": p["messages"], "replies": p["replies"],
                               "channels": len(p["channels"])} for p in people.values()),
                             key=lambda r: r["messages"], reverse=True)
        recent.sort(key=lambda r: r["ts"], reverse=True)

        span = days or max(len(daily), 1)
        labels = []
        if daily:
            first = datetime.strptime(min(daily), "%Y-%m-%d")
            if days:
                first = max(first, (now - timedelta(days=days)).replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0))
            cursor_day, last_day = first, now.replace(tzinfo=None)
            while cursor_day <= last_day and len(labels) < 366:
                labels.append(cursor_day.strftime("%Y-%m-%d"))
                cursor_day += timedelta(days=1)

        return jsonify({
            "kpis": {
                "channels": len(channel_rows),
                "active_channels": sum(1 for r in channel_rows if r["messages"]),
                "messages": total_messages,
                "replies": total_replies,
                "active_people": len(people_rows),
                "avg_per_day": round(total_messages / span, 1) if span else 0,
            },
            "daily": {"labels": labels, "counts": [daily.get(l, 0) for l in labels]},
            "channels": channel_rows,
            "people": people_rows[:25],
            "recent": recent[:CU_CHAT_RECENT],
            "meta": {"range_days": days, "truncated_channels": truncated_channels,
                     "messages_capped": capped, "failed_channels": failed},
        })
    except ClickUpError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": f"ClickUp chat analytics failed: {e}"}), 500



# ==========================================
_OLLAMA_URL = (os.environ.get("OLLAMA_URL") or "http://localhost:11434").rstrip("/")
_LLM = {
    "groq": {"label": "Groq - free tier", "needs_key": True, "env_key": "GROQ_API_KEY",
             "model": "openai/gpt-oss-120b", "url": "https://api.groq.com/openai/v1/chat/completions",
             "key_url": "https://console.groq.com/keys"},
    "openrouter": {"label": "OpenRouter - free models", "needs_key": True, "env_key": "OPENROUTER_API_KEY",
                   "model": "openai/gpt-oss-120b:free",
                   "url": "https://openrouter.ai/api/v1/chat/completions", "key_url": "https://openrouter.ai/keys"},
    "ollama": {"label": "Ollama - runs on this computer, no key", "needs_key": False, "env_key": "",
               "model": "llama3.1:8b", "key_url": "https://ollama.com/download"},
    "gemini": {"label": "Google Gemini - free tier", "needs_key": True, "env_key": "GEMINI_API_KEY",
               "model": "gemini-2.0-flash", "key_url": "https://aistudio.google.com/apikey"},
}


def _llm_choice(data=None):
    """Provider id for this request: body.llmProvider, else LLM_PROVIDER from .env, else gemini."""
    from flask import has_request_context
    if data is None and has_request_context():
        data = request.get_json(silent=True)
    data = data if isinstance(data, dict) else {}
    pid = str(data.get("llmProvider") or os.environ.get("LLM_PROVIDER") or "gemini").strip().lower()
    return pid if pid in _LLM else "gemini"


_LLM_MODEL_CACHE = {}          # model that worked after an automatic switch (per provider, per server run)
_LLM_PREFER = {
    "groq": ["openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
    "openrouter": ["openai/gpt-oss-120b:free", "openai/gpt-oss-20b:free", "meta-llama/llama-3.3-70b-instruct:free"],
}
_LLM_SKIP = re.compile(r"(whisper|guard|tts|orpheus|embed|compound|transcri|speech|vision|image|moderation|rerank)", re.I)


def _llm_model(pid, fallback=None):
    return (os.environ.get(f"{pid.upper()}_MODEL", "").strip() or _LLM_MODEL_CACHE.get(pid)
            or fallback or _LLM[pid]["model"])


def _llm_candidates(pid, api_key, exclude=()):
    """Chat models the provider currently offers, best first. Providers retire models without notice."""
    spec = _LLM[pid]
    try:
        res = requests.get(spec["url"].rsplit("/chat/completions", 1)[0] + "/models",
                           headers={"Authorization": f"Bearer {api_key}"}, timeout=20)
        ids = [m.get("id") for m in (res.json().get("data") or []) if m.get("id")]
    except Exception:
        return []
    if pid == "openrouter":
        ids = [i for i in ids if i.endswith(":free")]
    ids = [i for i in ids if i not in exclude and not _LLM_SKIP.search(i)]
    ranked = [w for w in _LLM_PREFER.get(pid, []) if w in ids]
    return (ranked + [i for i in ids if i not in ranked])[:4]


def _llm_key(data):
    """Key typed in the UI, else the server's own key (logged-in sessions only). Local models need none."""
    key = str(data.get("llmApiKey") or "").strip()
    if key:
        return key
    spec = _LLM[_llm_choice(data)]
    if not spec["needs_key"]:
        return "local"
    if session.get("authenticated"):
        return os.environ.get(spec["env_key"], "").strip()
    return ""


def _llm_http_error(status, msg):
    if status in (401, 403):
        return f"API Error: the API key was rejected ({msg})."
    if status == 429:
        return "API Error: the free-tier rate limit was reached. Wait a minute and try again."
    if status == 413:
        return "API Error: the request is too large for this model's free limit. Try a shorter period."
    return f"API Error ({status}): {msg}"


def _llm_clean(text):
    text = re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()
    m = re.match(r"^```(?:markdown|md)?\s*\n(.*?)\n```$", text, flags=re.S)
    return (m.group(1) if m else text).strip()


def _llm_gemini(api_key, prompt, model):
    res = requests.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}",
        json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=90)
    rj = res.json()
    if "error" in rj:
        return None, f"API Error: {rj['error'].get('message', 'Gemini error')}"
    cands = rj.get("candidates") or []
    if not cands:
        return None, "Invalid AI response: no candidates."
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "\n".join(p.get("text", "") for p in parts if p.get("text")), None


def _llm_openai_compat(url, api_key, model, prompt, pid):
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    if pid == "openrouter":
        headers.update({"HTTP-Referer": "http://localhost", "X-Title": "Team Pulse"})

    def once(m):
        body = {"model": m, "temperature": 0.4, "messages": [{"role": "user", "content": prompt}]}
        if m.startswith("openai/gpt-oss"):
            body["reasoning_effort"] = "low"          # reports don't need long hidden reasoning
        res = requests.post(url, headers=headers, timeout=120, json=body)
        try:
            rj = res.json()
        except ValueError:
            rj = {}
        if res.status_code >= 400 or rj.get("error"):
            e = rj.get("error")
            msg = (e.get("message") if isinstance(e, dict) else e) or res.text[:200]
            return None, _llm_http_error(res.status_code, msg), res.status_code
        choices = rj.get("choices") or []
        if not choices:
            return None, "Invalid AI response: no choices.", res.status_code
        return (choices[0].get("message") or {}).get("content") or "", None, res.status_code

    text, err, status = once(model)
    pinned = bool(os.environ.get(f"{pid.upper()}_MODEL", "").strip())     # a model fixed in .env is never swapped
    if err and status in (400, 404) and "model" in err.lower() and not pinned:
        for alt in _llm_candidates(pid, api_key, exclude=(model,)):
            text, err, status = once(alt)
            if not err:
                _LLM_MODEL_CACHE[pid] = alt
                break
            if status not in (400, 404):
                break
    return text, err


def _llm_ollama(prompt, model):
    try:
        res = requests.post(f"{_OLLAMA_URL}/api/chat", timeout=300, json={
            "model": model, "stream": False, "options": {"temperature": 0.4},
            "messages": [{"role": "user", "content": prompt}]})
    except requests.exceptions.ConnectionError:
        return None, (f"Ollama is not running at {_OLLAMA_URL}. Install it from ollama.com, start it, "
                      f"then run:  ollama pull {model}")
    try:
        rj = res.json()
    except ValueError:
        rj = {}
    if res.status_code >= 400 or rj.get("error"):
        return None, f"Ollama error: {rj.get('error') or res.text[:200]}"
    return (rj.get("message") or {}).get("content") or "", None


def _gemini_text(api_key: str, prompt: str, model: str = "gemini-2.0-flash"):
    """Single place for LLM calls. Returns (text, error). Provider comes from the request / .env."""
    pid = _llm_choice()
    spec = _LLM[pid]
    if spec["needs_key"] and not api_key:
        return None, "AI API Key missing."
    try:
        if pid == "gemini":
            text, err = _llm_gemini(api_key, prompt, _llm_model(pid, model))
        elif pid == "ollama":
            text, err = _llm_ollama(prompt, _llm_model(pid))
        else:
            text, err = _llm_openai_compat(spec["url"], api_key, _llm_model(pid), prompt, pid)
        if err:
            return None, err
        text = _llm_clean(text)
        return (text, None) if text else (None, "Invalid AI response: empty text.")
    except Exception as e:
        return None, f"Server Error: {e}"


@app.route("/api/llm/providers", methods=["GET"])
def api_llm_providers():
    """Which AI providers exist and which are already set up on the server (never returns key values)."""
    out = []
    for pid, spec in _LLM.items():
        configured = bool(os.environ.get(spec["env_key"], "").strip()) if spec["needs_key"] else False
        note = ""
        if pid == "ollama":
            try:
                configured = requests.get(f"{_OLLAMA_URL}/api/tags", timeout=1.5).ok
                note = f"Runs on this computer. Model: {_llm_model(pid)}"
            except Exception:
                note = f"Ollama was not detected at {_OLLAMA_URL}. Start it and run: ollama pull {_llm_model(pid)}"
        out.append({"id": pid, "label": spec["label"], "needs_key": spec["needs_key"], "configured": configured,
                    "model": _llm_model(pid), "key_url": spec["key_url"], "note": note})
    default = os.environ.get("LLM_PROVIDER", "").strip().lower()
    if default not in _LLM:
        default = next((p["id"] for p in out if p["configured"]), "groq")
    return jsonify({"providers": out, "default": default})


@app.route("/api/clickup/ai", methods=["POST"])
def api_clickup_ai():
    """AI summary of the ClickUp view (mode=summary) or review of one member (mode=member)."""
    data = request.json or {}
    api_key = _llm_key(data)
    if not api_key:
        return jsonify({"error": "AI API Key missing."}), 400
    ctx = data.get("context") or {}
    kpis = ctx.get("kpis") or {}
    scope = ctx.get("scope") or "ClickUp"
    window = f"last {ctx.get('range_days')} days" if ctx.get("range_days") else "all time"
    chat = ctx.get("chat") or {}
    ck = chat.get("kpis") or {}

    kpi_line = (f"{kpis.get('total_tasks', 0)} tasks, {kpis.get('completed_tasks', 0)} done "
                f"({kpis.get('completion_rate', 0)}%), {kpis.get('open_tasks', 0)} open, "
                f"{kpis.get('overdue', 0)} overdue, {kpis.get('blocked', 0)} blocked, "
                f"{kpis.get('stale', 0)} stale, {kpis.get('unassigned', 0)} unassigned, "
                f"avg cycle {kpis.get('avg_cycle_days')} days, "
                f"{kpis.get('time_spent_hours', 0)}h tracked of {kpis.get('time_estimated_hours', 0)}h estimated")
    chat_line = (f"{ck.get('messages', 0)} messages in {ck.get('channels', 0)} channels, "
                 f"{ck.get('active_people', 0)} people talking, {ck.get('avg_per_day', 0)} per day"
                 if ck else "Chat data not available")

    mode = data.get("mode") or "summary"
    if mode == "member":
        name = str(data.get("member") or "").strip()
        member = next((m for m in ctx.get("members", []) if m.get("name") == name), None)
        if not member:
            return jsonify({"error": "Member not found in the current view."}), 404
        theirs = [r for r in ctx.get("at_risk", []) if name in (r.get("assignees") or "")][:15]
        talk = next((p for p in chat.get("people", []) if p.get("name") == name), None)
        risk_lines = "\n".join(f"- {r['name']} [{r['project']}] {', '.join(r['reasons'])}" for r in theirs) or "None"
        talk_line = (f"{talk['messages']} chat messages ({talk['replies']} replies) across {talk['channels']} channels"
                     if talk else "No chat messages found for this person in the window")
        prompt = f"""You are an Engineering Director reviewing "{name}" using ClickUp task and chat data.
Scope: {scope}. Activity window: {window}.

PERSON
- Tasks created/assigned in window: {member.get('created')}, completed: {member.get('completed')} ({member.get('completion_rate')}%)
- Open now: {member.get('open_now')}, overdue: {member.get('overdue_now')}, blocked: {member.get('blocked_now')}
- Average cycle time: {member.get('avg_cycle_days')} days, time tracked: {member.get('time_spent_hours')}h
- Chat: {talk_line}

THEIR AT-RISK OPEN TASKS
{risk_lines}

TEAM CONTEXT: {kpi_line}

Write a Markdown review with sections:
### Overall Verdict
### Strengths
### Areas for Improvement
### Collaboration & Chat
### Recommended Actions
Use the numbers above. Do not invent metrics. If chat data is missing, say so rather than guessing."""
    else:
        projects = "\n".join(
            f"- {p['name']}: {p['total']} tasks, {p['open']} open, {p['overdue']} overdue, "
            f"{p['blocked']} blocked, {p['stale']} stale, {p['completion_rate']}% complete"
            for p in (ctx.get("projects") or [])[:10]) or "None"
        members = "\n".join(
            f"- {m['name']}: {m['completed']} completed, {m['open_now']} open, "
            f"{m['overdue_now']} overdue, {m['blocked_now']} blocked"
            for m in (ctx.get("members") or [])[:10]) or "None"
        risky = "\n".join(f"- {r['name']} [{r['project']}] {r['assignees']}: {', '.join(r['reasons'])}"
                          for r in (ctx.get("at_risk") or [])[:10]) or "None"
        talkers = ", ".join(f"{p['name']} ({p['messages']})" for p in (chat.get("people") or [])[:5]) or "n/a"
        prompt = f"""You are an Engineering Manager writing a ClickUp workspace briefing.
Scope: {scope}. Activity window: {window}.

TASKS: {kpi_line}
Created in window: {kpis.get('created_in_range', 0)}, completed in window: {kpis.get('completed_in_range', 0)}

PROJECTS
{projects}

MEMBERS
{members}

WORST AT-RISK TASKS
{risky}

CHAT: {chat_line}. Most active: {talkers}

Write a concise Markdown briefing with sections:
### Executive Summary
### Delivery & Progress
### Risks & Blockers
### Team & Communication
### Recommended Actions
Reference actual numbers and name projects and people. Do not invent data."""

    text, err = _gemini_text(api_key, prompt)
    if err:
        return jsonify({"error": err}), 500 if err.startswith("Server") else 400
    return jsonify({"report": text})


# ==========================================
# FALLBACK / MISC
# ==========================================
@app.route("/api/data")
def api_data_fallback():
    """Fallback route so older templates won't 404."""
    return jsonify({
        "rows": [],
        "user_totals": {},
        "project_totals": {},
        "activity": {},
        "message": "Use /api/unified/data, /api/team-pulse/merged, or /api/jira/data.",
    })


@app.route("/api/logout", methods=["POST"])
def api_logout():
    session.clear()
    return jsonify({"success": True})


@app.route("/")
def dashboard():
    return render_template("dashboard.html")

# ==========================================
# CLICKUP WORKSPACE / SPACE / PROJECT FETCHERS
# ==========================================
from clickup import _clickup_teams, _clickup_spaces, _clickup_space_lists, ClickUpError

# ==========================================
# DIRECT OAUTH CONFIG ROUTE (Bypass Blueprint)
# ==========================================
@app.route("/oauth/<provider>/config", methods=["POST"])
def direct_oauth_config(provider):
    from database import save_oauth_client, SessionLocal
    from flask import session

    # Check if Admin is logged in
    if not session.get("authenticated"):
        return jsonify({"error": "Unauthorized. Please log in as Admin first."}), 401

    data = request.json or {}
    cid = str(data.get("client_id") or "").strip()
    secret = str(data.get("client_secret") or "").strip()

    if not cid or not secret:
        return jsonify({"error": "Client ID and Client Secret are required."}), 400

    db = SessionLocal()
    try:
        save_oauth_client(db, provider, cid, secret)
        return jsonify({"success": True})
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    finally:
        db.close()
init_oauth(app)

if __name__ == "__main__":
    app.run(debug=False, host="0.0.0.0", port=5000)