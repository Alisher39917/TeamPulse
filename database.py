"""
Team Pulse database layer (SQLAlchemy).

Production: PostgreSQL. Set the DATABASE_URL env var (Railway, Neon, Heroku-style URLs all work):
    DATABASE_URL=postgresql://user:pass@host:5432/dbname
Local development: leave DATABASE_URL unset and a SQLite file `team_pulse.db` is used instead.

Schema Overview
---------------
EmployeeSnapshot          -- daily trend cache (UNCHANGED; Team Overview reads it)
MeetingSnapshot           -- Slack meetings          (UNCHANGED)
ProjectMapping            -- project links saved in DB (replaces browser localStorage)
ReportRun                 -- one row per "Save Report" click
ReportEmployeeMetric      -- full 55-column metrics per (report_run, employee)
PlatformRaw               -- full API JSON per (report_run, platform) for audit
EmployeeComparison        -- cached AI comparison results

Dropped by migration (schemas archived to deprecated_schemas.sql):
  performance_reviews, review_snapshots
"""
import os
import json
import re
from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import (
    Column, Date, DateTime, Float, Integer, String, Text, UniqueConstraint, Index,
    ForeignKey, create_engine, inspect, text,
)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _normalize_db_url(url):
    """Hosting providers hand out postgres:// or postgresql:// URLs; SQLAlchemy needs a driver name."""
    url = (url or "").strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _normalize_db_url(os.environ.get("DATABASE_URL")) \
    or f"sqlite:///{os.path.join(BASE_DIR, 'team_pulse.db')}"
IS_SQLITE = DATABASE_URL.startswith("sqlite")

_engine_kwargs = {"future": True, "pool_pre_ping": True}
if IS_SQLITE:
    _engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    # Hosted Postgres drops idle connections: keep the pool small and recycle connections early.
    _engine_kwargs.update(pool_size=5, max_overflow=5, pool_recycle=300)
    _engine_kwargs["connect_args"] = {"connect_timeout": 10}

engine = create_engine(DATABASE_URL, **_engine_kwargs)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
Base = declarative_base()


# ==========================================
# MODELS
# ==========================================

class EmployeeSnapshot(Base):
    """Daily trend cache — UNCHANGED from the existing schema.

    Team Overview reads this table. Do not modify: the 6 legacy rows
    in the live DB would be orphaned. New detailed per-report data goes
    into ReportEmployeeMetric instead.
    """
    __tablename__ = "employee_snapshots"

    id = Column(Integer, primary_key=True)
    platform = Column(String(20), nullable=False)              # jira | github | slack | clickup
    employee_key = Column(String(200), nullable=False)
    employee_name = Column(String(200), nullable=False)
    snapshot_date = Column(Date, nullable=False)
    project = Column(String(200), default="")

    # Jira
    tasks = Column(Integer, default=0)
    tasks_done = Column(Integer, default=0)
    tasks_in_progress = Column(Integer, default=0)
    tasks_blocked = Column(Integer, default=0)
    tasks_overdue = Column(Integer, default=0)
    story_points = Column(Float, default=0)
    # GitHub
    commits = Column(Integer, default=0)
    prs = Column(Integer, default=0)
    reviews = Column(Integer, default=0)
    issues_resolved = Column(Integer, default=0)
    # Slack
    messages = Column(Integer, default=0)
    blockers_raised = Column(Integer, default=0)
    help_requests = Column(Integer, default=0)
    after_hours = Column(Integer, default=0)

    risk_score = Column(Float, default=0)
    risk_label = Column(String(30), default="Healthy")
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("platform", "employee_key", "snapshot_date", name="uq_snapshot"),
        Index("ix_snapshot_date", "snapshot_date"),
        Index("ix_snapshot_platform", "platform"),
    )


class MeetingSnapshot(Base):
    """Slack meetings — UNCHANGED."""
    __tablename__ = "meeting_snapshots"

    id = Column(Integer, primary_key=True)
    title = Column(String(300), nullable=False)
    starts_at = Column(DateTime, nullable=False)
    organizer = Column(String(200), default="")
    attendees = Column(Integer, default=0)
    channel = Column(String(200), default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("title", "starts_at", name="uq_meeting"),)


class ProjectMapping(Base):
    """Project mapping saved in the DB (was previously browser localStorage only)."""
    __tablename__ = "project_mappings"

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False, unique=True)
    jira_key = Column(String(50), default="")
    github_repo = Column(String(200), default="")
    slack_channel = Column(String(50), default="")
    clickup_workspace = Column(String(50), default="")
    clickup_space = Column(String(50), default="")
    clickup_project = Column(String(200), default="")
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class ReportRun(Base):
    """One row per Save Report click. Metadata of a snapshot of the team."""
    __tablename__ = "report_runs"

    id = Column(Integer, primary_key=True)
    name = Column(String(300), nullable=False)
    project_name = Column(String(200), default="")
    jira_key = Column(String(50), default="")
    github_repo = Column(String(200), default="")
    slack_channel = Column(String(50), default="")
    clickup_workspace = Column(String(50), default="")
    clickup_space = Column(String(50), default="")
    clickup_project = Column(String(200), default="")

    range_start = Column(Date, nullable=False)
    range_end = Column(Date, nullable=False)
    days_covered = Column(Integer, default=0)

    employees_count = Column(Integer, default=0)
    rows_written = Column(Integer, default=0)
    platforms_present = Column(String(100), default="")   # e.g. "jira,github,slack"

    notes = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (Index("ix_run_created", "created_at"),)


class ReportEmployeeMetric(Base):
    """Full 55-column metrics per (report_run, employee).

    One row per employee per report. Platforms not linked are marked as 0 and
    their names do not appear in `platforms_present`.
    """
    __tablename__ = "report_employee_metrics"

    id = Column(Integer, primary_key=True)
    report_run_id = Column(Integer, ForeignKey("report_runs.id", ondelete="CASCADE"), nullable=False)
    employee_key = Column(String(200), nullable=False)
    employee_name = Column(String(200), nullable=False)
    platforms_present = Column(String(100), default="")   # "jira,github,slack,clickup"

    # --- Jira (11) ---
    jira_tasks = Column(Integer, default=0)
    jira_done = Column(Integer, default=0)
    jira_in_progress = Column(Integer, default=0)
    jira_blocked = Column(Integer, default=0)
    jira_overdue = Column(Integer, default=0)
    jira_story_points = Column(Float, default=0)
    jira_bugs = Column(Integer, default=0)
    jira_bugs_fixed = Column(Integer, default=0)
    jira_high_priority = Column(Integer, default=0)
    jira_logged_hours = Column(Float, default=0)
    jira_remaining_hours = Column(Float, default=0)
    jira_avg_cycle_days = Column(Float, default=0)
    jira_due_date_compliance = Column(Float, default=0)
    jira_todo = Column(Integer, default=0)
    jira_cancelled = Column(Integer, default=0)

    # --- GitHub (10) ---
    gh_commits = Column(Integer, default=0)
    gh_prs = Column(Integer, default=0)
    gh_prs_merged = Column(Integer, default=0)
    gh_reviews = Column(Integer, default=0)
    gh_issues_resolved = Column(Integer, default=0)
    gh_lines_added = Column(Integer, default=0)
    gh_lines_deleted = Column(Integer, default=0)
    gh_pr_turnaround_days = Column(Float, default=0)
    gh_open_prs = Column(Integer, default=0)
    gh_closed_prs = Column(Integer, default=0)

    # --- Slack (11) ---
    slack_messages = Column(Integer, default=0)
    slack_blockers_raised = Column(Integer, default=0)
    slack_help_requests = Column(Integer, default=0)
    slack_after_hours = Column(Integer, default=0)
    slack_mentions_received = Column(Integer, default=0)
    slack_mentions_unanswered = Column(Integer, default=0)
    slack_replies_given = Column(Integer, default=0)
    slack_meetings_started = Column(Integer, default=0)
    slack_huddles = Column(Integer, default=0)
    slack_avg_reply_minutes = Column(Float, default=0)
    slack_active_days = Column(Integer, default=0)

    # --- ClickUp (14) ---
    cu_tasks_created = Column(Integer, default=0)
    cu_tasks_completed = Column(Integer, default=0)
    cu_tasks_open = Column(Integer, default=0)
    cu_tasks_overdue = Column(Integer, default=0)
    cu_tasks_blocked = Column(Integer, default=0)
    cu_tasks_stale = Column(Integer, default=0)
    cu_tasks_unassigned = Column(Integer, default=0)
    cu_completion_rate = Column(Float, default=0)
    cu_avg_cycle_days = Column(Float, default=0)
    cu_time_spent_hours = Column(Float, default=0)
    cu_time_estimated_hours = Column(Float, default=0)
    cu_chat_messages = Column(Integer, default=0)
    cu_chat_replies = Column(Integer, default=0)
    cu_chat_channels = Column(Integer, default=0)

    # --- derived (4) ---
    total_activity = Column(Integer, default=0)
    risk_score = Column(Float, default=0)
    risk_label = Column(String(30), default="Healthy")
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("report_run_id", "employee_key", name="uq_run_employee"),
        Index("ix_metric_run", "report_run_id"),
    )


class PlatformRaw(Base):
    """Full API JSON per (report_run, platform). Audit / re-derivation source."""
    __tablename__ = "platform_raw"

    id = Column(Integer, primary_key=True)
    report_run_id = Column(Integer, ForeignKey("report_runs.id", ondelete="CASCADE"), nullable=False)
    platform = Column(String(20), nullable=False)          # jira | github | slack | clickup
    raw_json = Column(Text, nullable=False)                # JSON string
    bytes_size = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("report_run_id", "platform", name="uq_raw_run_platform"),
    )


class EmployeeComparison(Base):
    """Cached AI comparison between two report runs for one employee."""
    __tablename__ = "employee_comparisons"

    id = Column(Integer, primary_key=True)
    run_a_id = Column(Integer, ForeignKey("report_runs.id", ondelete="CASCADE"), nullable=False)
    run_b_id = Column(Integer, ForeignKey("report_runs.id", ondelete="CASCADE"), nullable=False)
    employee_key = Column(String(200), nullable=False)
    employee_name = Column(String(200), nullable=False)
    report_md = Column(Text, default="")
    verdict = Column(String(50), default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("run_a_id", "run_b_id", "employee_key", name="uq_compare_pair_employee"),
    )


class AppSetting(Base):
    """Small key/value store (JSON in `value`). Used for per-platform criteria."""
    __tablename__ = "app_settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class OAuthConnection(Base):
    """One OAuth connection per provider (jira | github | slack | clickup).

    This app has no user accounts, so a connection is shared by everyone who can open the
    dashboard. Tokens are encrypted at rest when TEAM_PULSE_ENC_KEY is set (Fernet key).
    """
    __tablename__ = "oauth_connections"

    id = Column(Integer, primary_key=True)
    provider = Column(String(20), nullable=False, unique=True)
    access_token = Column(Text, nullable=False)
    refresh_token = Column(Text, default="")
    expires_at = Column(DateTime, nullable=True)
    account = Column(String(300), default="")
    extra = Column(Text, default="{}")                    # JSON: cloud_id, domain, email, team ...
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SavedReport(Base):
    """A report the user saved from any page. Stored as Markdown; the PDF is rebuilt on demand."""
    __tablename__ = "saved_reports"

    id = Column(Integer, primary_key=True)
    title = Column(String(300), nullable=False)
    source = Column(String(50), default="")          # page it came from: overview | jira | compare | ai-review ...
    subtitle = Column(String(500), default="")
    badge = Column(String(60), default="")
    body_md = Column(Text, nullable=False)
    checks_json = Column(Text, default="")            # optional criteria table (JSON list)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (Index("ix_saved_reports_created", "created_at"),)


# ==========================================
# SETUP / MIGRATION
# ==========================================

DEPRECATED_TABLES = ("performance_reviews", "review_snapshots")


def _archive_deprecated_schemas(insp):
    """Write DDL of tables we're about to drop to deprecated_schemas.sql."""
    present = [t for t in DEPRECATED_TABLES if insp.has_table(t)]
    if not present:
        return
    if not IS_SQLITE:
        return          # the archive query reads sqlite_master; hosted disks are read-only/ephemeral anyway
    path = os.path.join(BASE_DIR, "deprecated_schemas.sql")
    mode = "a" if os.path.exists(path) else "w"
    with open(path, mode, encoding="utf-8") as f:
        if mode == "w":
            f.write("-- Schemas of tables dropped by Team Pulse migration.\n")
            f.write(f"-- First archived: {datetime.utcnow().isoformat()}Z\n")
            f.write("-- These tables were empty. Kept here for reference only.\n\n")
        for t in present:
            with engine.begin() as conn:
                row = conn.execute(
                    text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:name"),
                    {"name": t},
                ).fetchone()
            if row and row[0]:
                f.write(f"-- ===== {t} =====\n{row[0]};\n\n")

def _drop_deprecated_tables(insp):
    """Drop dead tables. Their schemas are archived to deprecated_schemas.sql first."""
    present = [t for t in DEPRECATED_TABLES if insp.has_table(t)]
    if not present:
        return
    _archive_deprecated_schemas(insp)
    with engine.begin() as conn:
        # review_snapshots has FK to performance_reviews; drop child first
        for t in reversed(present):
            count = conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() or 0
            conn.execute(text(f"DROP TABLE IF EXISTS {t}" + ("" if IS_SQLITE else " CASCADE")))
            print(f"[database] dropped: {t} ({count} rows, schema archived in deprecated_schemas.sql)")


def _rebuild_project_mappings_if_needed(insp):
    """project_mappings is currently empty. If the schema has the old columns and
    lacks clickup_workspace/clickup_project, DROP+CREATE fresh. Data-safe because
    the table is empty (verified before any change)."""
    if not insp.has_table("project_mappings"):
        return
    cols = {c["name"] for c in insp.get_columns("project_mappings")}
    has_new = "clickup_workspace" in cols and "clickup_project" in cols
    if has_new:
        return
    with engine.begin() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM project_mappings")).scalar() or 0
        if count > 0:
            print(f"[database] WARN: project_mappings has {count} rows but old schema. "
                  f"Keeping table; new columns will be added by SQLAlchemy.")
            return
        conn.execute(text("DROP TABLE IF EXISTS project_mappings"))
        print("[database] rebuilt: project_mappings (was empty, adding ClickUp columns)")


def _init_db_impl():
    """Create missing tables, run safe migrations, print what happened."""
    insp = inspect(engine)

    # 1) dead tables
    _drop_deprecated_tables(insp)

    # 2) project_mappings old->new (only if empty)
    _rebuild_project_mappings_if_needed(insp)

    # 3) create the new tables
    Base.metadata.create_all(engine)

    # 4) note the untouched live tables
    insp = inspect(engine)  # refresh after any drops
    if insp.has_table("employee_snapshots"):
        with engine.begin() as conn:
            n = conn.execute(text("SELECT COUNT(*) FROM employee_snapshots")).scalar() or 0
        print(f"[database] preserved: employee_snapshots ({n} rows, untouched trend cache)")
    if insp.has_table("meeting_snapshots"):
        with engine.begin() as conn:
            n = conn.execute(text("SELECT COUNT(*) FROM meeting_snapshots")).scalar() or 0
        print(f"[database] preserved: meeting_snapshots ({n} rows)")

    print("[database] ready.")


def init_db():
    """Create tables / run migrations. On Postgres an advisory lock makes this safe when several
    gunicorn workers start at the same moment (otherwise they race on CREATE TABLE)."""
    if IS_SQLITE:
        return _init_db_impl()
    with engine.connect() as lock_conn:
        lock_conn.execute(text("SELECT pg_advisory_lock(727274)"))
        try:
            _init_db_impl()
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(727274)"))
            lock_conn.commit()


# ==========================================
# HELPERS
# ==========================================

def _key(name: str) -> str:
    s = str(name or "").lower().strip().split("@")[0]
    s = re.sub(r"[._\-]", " ", s)
    s = re.sub(r"[^a-z0-9 ]", "", s)
    return re.sub(r"\s+", " ", s).strip() or "unknown"


def _label_from_risk(risk: float) -> str:
    if risk >= 60:
        return "At Risk"
    if risk >= 30:
        return "On Track"
    return "High Performer"


def _upsert_trend(db, platform, name, day, project, **metrics):
    """Write to the daily trend cache (existing table, unchanged)."""
    row = (db.query(EmployeeSnapshot)
             .filter_by(platform=platform, employee_key=_key(name), snapshot_date=day)
             .one_or_none())
    if row is None:
        row = EmployeeSnapshot(platform=platform, employee_key=_key(name),
                               employee_name=name, snapshot_date=day)
        db.add(row)
        # autoflush is off: without this a second row for the same person/day in one batch is not
        # found by the query above, gets inserted again, and the unique constraint fails the whole
        # platform's save (this is what silently stopped ClickUp from updating).
        db.flush()
    row.project = project or row.project or ""
    for k, v in metrics.items():
        setattr(row, k, v)
    return row


# ==========================================
# INGEST — one Save Report call
# ==========================================

def ingest_report_run(db, *, name, mapping, start_date, end_date,
                      jira=None, github=None, slack=None, clickup=None,
                      employees=None, save_raw=True) -> dict:
    """Persist one Save Report click.

    Input:
      name        -- display name (e.g. "Weapon Detection — Week 45")
      mapping     -- dict with project/jira_key/github_repo/slack_channel/clickup_* keys
      start_date  -- datetime.date
      end_date    -- datetime.date
      jira,github,slack,clickup -- raw API response dicts (may be None if platform not linked)
      employees   -- list of merged per-employee dicts:
                    { name, jira:{}, github:{}, slack:{}, clickup:{}, risk, riskLabel, platforms_present }
      save_raw    -- store platform_raw JSON blobs (default True)

    Returns:
      { "run_id": ..., "rows_written": ..., "platforms_present": "..." }
    """
    run = ReportRun(
        name=name,
        project_name=mapping.get("name", ""),
        jira_key=mapping.get("jiraKey", "") or mapping.get("jira_key", ""),
        github_repo=mapping.get("githubRepo", "") or mapping.get("github_repo", ""),
        slack_channel=mapping.get("slackChannel", "") or mapping.get("slack_channel", ""),
        clickup_workspace=mapping.get("clickupWorkspace", "") or mapping.get("clickup_workspace", ""),
        clickup_space=mapping.get("clickupSpace", "") or mapping.get("clickup_space", ""),
        clickup_project=mapping.get("clickupProject", "") or mapping.get("clickup_project", ""),
        range_start=start_date,
        range_end=end_date,
        days_covered=(end_date - start_date).days + 1,
    )
    db.add(run)
    db.flush()   # get run.id

    platforms = []
    if jira is not None:    platforms.append("jira")
    if github is not None:  platforms.append("github")
    if slack is not None:   platforms.append("slack")
    if clickup is not None: platforms.append("clickup")
    run.platforms_present = ",".join(platforms)

    # store raw API payloads
    if save_raw:
        for pname, payload in (("jira", jira), ("github", github), ("slack", slack), ("clickup", clickup)):
            if payload is None:
                continue
            try:
                raw = json.dumps(payload, default=str)
            except Exception:
                raw = "{}"
            db.add(PlatformRaw(
                report_run_id=run.id, platform=pname,
                raw_json=raw, bytes_size=len(raw),
            ))

    # per-employee metrics
    rows_written = 0
    for e in employees or []:
        name_e = e.get("name") or "unknown"
        j = e.get("jira") or {}
        g = e.get("github") or {}
        s = e.get("slack") or {}
        c = e.get("clickup") or {}
        present = e.get("platforms_present") or ",".join(platforms)

        row = ReportEmployeeMetric(
            report_run_id=run.id,
            employee_key=_key(name_e),
            employee_name=name_e,
            platforms_present=present,

            # Jira
            jira_tasks=int(j.get("tasks", 0) or 0),
            jira_done=int(j.get("done", 0) or 0),
            jira_in_progress=int(j.get("in_progress", 0) or 0),
            jira_blocked=int(j.get("blocked", 0) or 0),
            jira_overdue=int(j.get("overdue", 0) or 0),
            jira_story_points=float(j.get("story_points", j.get("sp", 0)) or 0),
            jira_bugs=int(j.get("bugs", 0) or 0),
            jira_bugs_fixed=int(j.get("bugs_fixed", 0) or 0),
            jira_high_priority=int(j.get("high_priority", 0) or 0),
            jira_logged_hours=float(j.get("logged_hours", 0) or 0),
            jira_remaining_hours=float(j.get("remaining_hours", 0) or 0),
            jira_avg_cycle_days=float(j.get("avg_cycle_days", 0) or 0),
            jira_due_date_compliance=float(j.get("due_date_compliance", 0) or 0),
            jira_todo=int(j.get("todo", 0) or 0),
            jira_cancelled=int(j.get("cancelled", 0) or 0),

            # GitHub
            gh_commits=int(g.get("commits", 0) or 0),
            gh_prs=int(g.get("prs", 0) or 0),
            gh_prs_merged=int(g.get("prs_merged", 0) or 0),
            gh_reviews=int(g.get("reviews", 0) or 0),
            gh_issues_resolved=int(g.get("issues_resolved", 0) or 0),
            gh_lines_added=int(g.get("lines_added", 0) or 0),
            gh_lines_deleted=int(g.get("lines_deleted", 0) or 0),
            gh_pr_turnaround_days=float(g.get("pr_turnaround_days", 0) or 0),
            gh_open_prs=int(g.get("open_prs", 0) or 0),
            gh_closed_prs=int(g.get("closed_prs", 0) or 0),

            # Slack
            slack_messages=int(s.get("messages", 0) or 0),
            slack_blockers_raised=int(s.get("blockers", 0) or 0),
            slack_help_requests=int(s.get("help", 0) or 0),
            slack_after_hours=int(s.get("after_hours", 0) or 0),
            slack_mentions_received=int(s.get("mentions_received", 0) or 0),
            slack_mentions_unanswered=int(s.get("mentions_unanswered", 0) or 0),
            slack_replies_given=int(s.get("replies_given", 0) or 0),
            slack_meetings_started=int(s.get("meetings_started", 0) or 0),
            slack_huddles=int(s.get("huddles", 0) or 0),
            slack_avg_reply_minutes=float(s.get("avg_reply_minutes", 0) or 0),
            slack_active_days=int(s.get("active_days", 0) or 0),

            # ClickUp
            cu_tasks_created=int(c.get("created", 0) or 0),
            cu_tasks_completed=int(c.get("completed", 0) or 0),
            cu_tasks_open=int(c.get("open_now", 0) or 0),
            cu_tasks_overdue=int(c.get("overdue_now", 0) or 0),
            cu_tasks_blocked=int(c.get("blocked_now", 0) or 0),
            cu_tasks_stale=int(c.get("stale_now", 0) or 0),
            cu_tasks_unassigned=int(c.get("unassigned_now", 0) or 0),
            cu_completion_rate=float(c.get("completion_rate", 0) or 0),
            cu_avg_cycle_days=float(c.get("avg_cycle_days", 0) or 0),
            cu_time_spent_hours=float(c.get("time_spent_hours", 0) or 0),
            cu_time_estimated_hours=float(c.get("time_estimated_hours", 0) or 0),
            cu_chat_messages=int(c.get("chat_messages", 0) or 0),
            cu_chat_replies=int(c.get("chat_replies", 0) or 0),
            cu_chat_channels=int(c.get("chat_channels", 0) or 0),

            # derived
            total_activity=int(e.get("total_activity", 0) or 0),
            risk_score=float(e.get("risk", 0) or 0),
            risk_label=e.get("riskLabel") or _label_from_risk(float(e.get("risk", 0) or 0)),
        )
        db.add(row)
        rows_written += 1

        # mirror into the daily trend cache (C1: keep cache)
        day = end_date
        project = mapping.get("name", "")
        if "jira" in present:
            _upsert_trend(db, "jira", name_e, day, project,
                          tasks=int(j.get("tasks", 0) or 0),
                          tasks_done=int(j.get("done", 0) or 0),
                          tasks_in_progress=int(j.get("in_progress", 0) or 0),
                          tasks_blocked=int(j.get("blocked", 0) or 0),
                          tasks_overdue=int(j.get("overdue", 0) or 0),
                          story_points=float(j.get("story_points", j.get("sp", 0)) or 0),
                          risk_score=float(e.get("risk", 0) or 0),
                          risk_label=e.get("riskLabel") or _label_from_risk(float(e.get("risk", 0) or 0)))
        if "github" in present:
            _upsert_trend(db, "github", name_e, day, project,
                          commits=int(g.get("commits", 0) or 0),
                          prs=int(g.get("prs", 0) or 0),
                          reviews=int(g.get("reviews", 0) or 0),
                          issues_resolved=int(g.get("issues_resolved", 0) or 0),
                          risk_score=float(e.get("risk", 0) or 0),
                          risk_label=e.get("riskLabel") or _label_from_risk(float(e.get("risk", 0) or 0)))
        if "slack" in present:
            _upsert_trend(db, "slack", name_e, day, project,
                          messages=int(s.get("messages", 0) or 0),
                          blockers_raised=int(s.get("blockers", 0) or 0),
                          help_requests=int(s.get("help", 0) or 0),
                          after_hours=int(s.get("after_hours", 0) or 0),
                          risk_score=float(e.get("risk", 0) or 0),
                          risk_label=e.get("riskLabel") or _label_from_risk(float(e.get("risk", 0) or 0)))
        if "clickup" in present:
            _upsert_trend(db, "clickup", name_e, day, project,
                          tasks=int(c.get("created", 0) or 0),
                          tasks_done=int(c.get("completed", 0) or 0),
                          tasks_overdue=int(c.get("overdue_now", 0) or 0),
                          tasks_blocked=int(c.get("blocked_now", 0) or 0),
                          risk_score=float(e.get("risk", 0) or 0),
                          risk_label=e.get("riskLabel") or _label_from_risk(float(e.get("risk", 0) or 0)))

    run.employees_count = rows_written
    run.rows_written = rows_written
    db.commit()
    return {"run_id": run.id, "rows_written": rows_written, "platforms_present": run.platforms_present}


# ==========================================
# QUERIES
# ==========================================

COMPARABLE_FIELDS = [
    # (field name, display label, direction)  direction: 'up' = higher is better, 'down' = lower is better
    ("jira_tasks",            "Jira tasks",              "neutral"),
    ("jira_done",             "Jira done",               "up"),
    ("jira_in_progress",      "Jira in progress",        "neutral"),
    ("jira_blocked",          "Jira blocked",            "down"),
    ("jira_overdue",          "Jira overdue",            "down"),
    ("jira_story_points",     "Jira story points",       "up"),
    ("jira_bugs",             "Jira bugs",               "down"),
    ("jira_bugs_fixed",       "Jira bugs fixed",         "up"),
    ("jira_high_priority",    "Jira high priority",      "down"),
    ("jira_logged_hours",     "Jira logged hours",       "neutral"),
    ("jira_remaining_hours",  "Jira remaining hours",    "down"),
    ("jira_avg_cycle_days",   "Jira avg cycle (d)",      "down"),
    ("jira_due_date_compliance", "Jira due-date compliance", "up"),

    ("gh_commits",            "GitHub commits",          "up"),
    ("gh_prs",                "GitHub PRs",              "up"),
    ("gh_prs_merged",         "GitHub PRs merged",       "up"),
    ("gh_reviews",            "GitHub reviews",          "up"),
    ("gh_issues_resolved",    "GitHub issues resolved",  "up"),
    ("gh_lines_added",        "GitHub lines added",      "up"),
    ("gh_lines_deleted",      "GitHub lines deleted",    "neutral"),
    ("gh_pr_turnaround_days", "GitHub PR turnaround (d)","down"),

    ("slack_messages",        "Slack messages",          "up"),
    ("slack_blockers_raised", "Slack blockers raised",   "down"),
    ("slack_help_requests",   "Slack help requests",     "neutral"),
    ("slack_after_hours",     "Slack after-hours",       "down"),
    ("slack_mentions_received","Slack mentions received","neutral"),
    ("slack_mentions_unanswered","Slack mentions unanswered","down"),
    ("slack_replies_given",   "Slack replies given",     "up"),
    ("slack_meetings_started","Slack meetings started",  "up"),
    ("slack_huddles",         "Slack huddles",           "up"),
    ("slack_avg_reply_minutes","Slack avg reply (min)",  "down"),
    ("slack_active_days",     "Slack active days",       "up"),

    ("cu_tasks_created",      "ClickUp created",         "neutral"),
    ("cu_tasks_completed",    "ClickUp completed",       "up"),
    ("cu_tasks_open",         "ClickUp open",            "down"),
    ("cu_tasks_overdue",      "ClickUp overdue",         "down"),
    ("cu_tasks_blocked",      "ClickUp blocked",         "down"),
    ("cu_tasks_stale",        "ClickUp stale",           "down"),
    ("cu_completion_rate",    "ClickUp completion %",    "up"),
    ("cu_avg_cycle_days",     "ClickUp avg cycle (d)",   "down"),
    ("cu_time_spent_hours",   "ClickUp time spent (h)",  "neutral"),
    ("cu_chat_messages",      "ClickUp chat messages",   "up"),
    ("cu_chat_replies",       "ClickUp chat replies",    "up"),

    ("total_activity",        "Total activity",          "up"),
    ("risk_score",            "Risk score",              "down"),
]


def list_runs(db, limit=100, project_name=None):
    q = db.query(ReportRun).order_by(ReportRun.created_at.desc())
    if project_name:
        q = q.filter(ReportRun.project_name == project_name)
    runs = q.limit(limit).all()
    return [{
        "id": r.id,
        "name": r.name,
        "project_name": r.project_name,
        "jira_key": r.jira_key,
        "github_repo": r.github_repo,
        "slack_channel": r.slack_channel,
        "clickup_space": r.clickup_space,
        "clickup_project": r.clickup_project,
        "range_start": r.range_start.isoformat() if r.range_start else None,
        "range_end": r.range_end.isoformat() if r.range_end else None,
        "days_covered": r.days_covered,
        "employees_count": r.employees_count,
        "platforms_present": r.platforms_present,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    } for r in runs]


def get_run(db, run_id):
    run = db.query(ReportRun).filter_by(id=run_id).one_or_none()
    if not run:
        return None
    metrics = (db.query(ReportEmployeeMetric)
                 .filter_by(report_run_id=run_id)
                 .order_by(ReportEmployeeMetric.employee_name).all())
    return {
        "run": {
            "id": run.id, "name": run.name, "project_name": run.project_name,
            "jira_key": run.jira_key, "github_repo": run.github_repo,
            "slack_channel": run.slack_channel,
            "clickup_workspace": run.clickup_workspace,
            "clickup_space": run.clickup_space, "clickup_project": run.clickup_project,
            "range_start": run.range_start.isoformat() if run.range_start else None,
            "range_end": run.range_end.isoformat() if run.range_end else None,
            "days_covered": run.days_covered,
            "employees_count": run.employees_count,
            "platforms_present": run.platforms_present,
            "created_at": run.created_at.isoformat() if run.created_at else None,
        },
        "employees": [_metric_to_dict(m) for m in metrics],
    }


def _metric_to_dict(m: ReportEmployeeMetric) -> dict:
    out = {"employee_key": m.employee_key, "employee_name": m.employee_name,
           "platforms_present": m.platforms_present}
    for field, _label, _dir in COMPARABLE_FIELDS:
        out[field] = getattr(m, field)
    return out


def delete_run(db, run_id):
    run = db.query(ReportRun).filter_by(id=run_id).one_or_none()
    if not run:
        return False
    # explicit cascade (SQLite doesn't enforce FK unless PRAGMA is set)
    db.query(ReportEmployeeMetric).filter_by(report_run_id=run_id).delete(synchronize_session=False)
    db.query(PlatformRaw).filter_by(report_run_id=run_id).delete(synchronize_session=False)
    db.query(EmployeeComparison).filter(
        (EmployeeComparison.run_a_id == run_id) | (EmployeeComparison.run_b_id == run_id)
    ).delete(synchronize_session=False)
    db.delete(run)
    db.commit()
    return True


def compare_runs(db, run_a_id, run_b_id):
    """Return per-employee delta table between two runs.

    Employees present only in A or only in B are marked so the UI can display
    them as 'Only in A' / 'Only in B' (C2: option B).
    """
    run_a = db.query(ReportRun).filter_by(id=run_a_id).one_or_none()
    run_b = db.query(ReportRun).filter_by(id=run_b_id).one_or_none()
    if not run_a or not run_b:
        return {"error": "run not found"}

    a_rows = {m.employee_key: m for m in db.query(ReportEmployeeMetric).filter_by(report_run_id=run_a_id).all()}
    b_rows = {m.employee_key: m for m in db.query(ReportEmployeeMetric).filter_by(report_run_id=run_b_id).all()}

    all_keys = sorted(set(a_rows) | set(b_rows))

    employees = []
    for k in all_keys:
        a = a_rows.get(k)
        b = b_rows.get(k)
        name = (b.employee_name if b else a.employee_name)
        present_status = "both"
        if a and not b:
            present_status = "only_a"
        elif b and not a:
            present_status = "only_b"

        metrics = []
        for field, label, direction in COMPARABLE_FIELDS:
            va = getattr(a, field, 0) if a else None
            vb = getattr(b, field, 0) if b else None
            if va is None and vb is None:
                continue
            if va is None:
                metrics.append({"field": field, "label": label, "a": None, "b": vb,
                                "delta": None, "pct": None, "direction": direction})
                continue
            if vb is None:
                metrics.append({"field": field, "label": label, "a": va, "b": None,
                                "delta": None, "pct": None, "direction": direction})
                continue
            delta = (vb or 0) - (va or 0)
            pct = round((delta / va * 100), 1) if va else None
            metrics.append({"field": field, "label": label, "a": va, "b": vb,
                            "delta": delta, "pct": pct, "direction": direction})

        employees.append({
            "employee_key": k,
            "employee_name": name,
            "present_status": present_status,
            "platforms_a": a.platforms_present if a else "",
            "platforms_b": b.platforms_present if b else "",
            "risk_a": a.risk_score if a else None,
            "risk_b": b.risk_score if b else None,
            "risk_label_a": a.risk_label if a else None,
            "risk_label_b": b.risk_label if b else None,
            "metrics": metrics,
        })

    return {
        "run_a": {"id": run_a.id, "name": run_a.name,
                  "range_start": run_a.range_start.isoformat(),
                  "range_end": run_a.range_end.isoformat()},
        "run_b": {"id": run_b.id, "name": run_b.name,
                  "range_start": run_b.range_start.isoformat(),
                  "range_end": run_b.range_end.isoformat()},
        "employees": employees,
    }


# ==========================================
# TEAM OVERVIEW (uses the daily cache; unchanged contract)
# ==========================================

# ==========================================
# PER-PLATFORM TRACKING
# Each platform is saved and compared only against ITSELF:
#   jira / slack / clickup -> state snapshots   (compare latest snapshot vs the one before)
#   github                 -> dated activity    (compare last N days vs the N days before)
# ==========================================
BOT_NAMES = {"slackbot", "jira", "github", "bot", "unknown", "github bot"}


# ==========================================
# OAUTH CONNECTION STORAGE
# ==========================================
def _fernet():
    key = os.environ.get("TEAM_PULSE_ENC_KEY", "").strip()
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(key.encode())
    except Exception as e:                       # missing package or malformed key
        print(f"[database] WARN: token encryption disabled ({e})")
        return None


def _enc(value):
    f = _fernet()
    return ("enc:" + f.encrypt(value.encode()).decode()) if (f and value) else (value or "")


def _dec(value):
    if value and value.startswith("enc:"):
        f = _fernet()
        if not f:
            raise RuntimeError("Stored tokens are encrypted but TEAM_PULSE_ENC_KEY is missing or invalid.")
        return f.decrypt(value[4:].encode()).decode()
    return value or ""


def save_connection(db, provider, access_token, refresh_token=None, expires_at=None, account="", extra=None):
    row = db.query(OAuthConnection).filter_by(provider=provider).one_or_none()
    if row is None:
        row = OAuthConnection(provider=provider, access_token="")
        db.add(row)
    row.access_token = _enc(access_token)
    if refresh_token is not None or row.refresh_token is None:
        row.refresh_token = _enc(refresh_token or "")
    row.expires_at = expires_at
    row.account = account or ""
    if extra is not None:
        row.extra = json.dumps(extra)
    db.commit()


def get_connection(db, provider):
    """Decrypted connection as a dict, or None."""
    row = db.query(OAuthConnection).filter_by(provider=provider).one_or_none()
    if row is None:
        return None
    return {"provider": row.provider, "access_token": _dec(row.access_token),
            "refresh_token": _dec(row.refresh_token), "expires_at": row.expires_at,
            "account": row.account or "", "extra": json.loads(row.extra or "{}")}


def delete_connection(db, provider):
    n = db.query(OAuthConnection).filter_by(provider=provider).delete(synchronize_session=False)
    db.commit()
    return n


def list_connections(db):
    """Connection summaries WITHOUT tokens (safe to send to the browser)."""
    out = {}
    for row in db.query(OAuthConnection).all():
        extra = json.loads(row.extra or "{}")
        out[row.provider] = {"account": row.account or "", "connected_at": row.created_at.isoformat() if row.created_at else None,
                             "email": extra.get("email", ""), "domain": extra.get("domain", ""),
                             "site_name": extra.get("site_name", "")}
    return out


# ==========================================
# PER-PLATFORM MANUAL CRITERIA
# When a platform's criteria are switched on, Team Overview classifies people on that platform
# by these rules instead of the built-in formula. A blank value switches that single rule off.
# Risk = share of active rules the person fails (0 = passes all, 100 = fails all).
# ==========================================
CRITERIA_RULES = {
    # key, label, metric field, operator, default
    "jira": [
        ("min_tasks_done",     "Min tasks done",          "tasks_done",     ">=", 5),
        ("min_completion_pct", "Min completion rate (%)", "completion_pct", ">=", 50),
        ("min_story_points",   "Min story points",        "story_points",   ">=", 10),
        ("max_blocked",        "Max blocked tasks",       "tasks_blocked",  "<=", 2),
        ("max_overdue",        "Max overdue tasks",       "tasks_overdue",  "<=", 1),
    ],
    "github": [
        ("min_commits",         "Min commits",          "commits",         ">=", 15),
        ("min_prs",             "Min pull requests",    "prs",             ">=", 3),
        ("min_reviews",         "Min code reviews",     "reviews",         ">=", 2),
        ("min_issues_resolved", "Min issues resolved",  "issues_resolved", ">=", 1),
    ],
    "slack": [
        ("min_messages",    "Min messages",               "messages",        ">=", 5),
        ("max_blockers",    "Max blockers raised",        "blockers_raised", "<=", 2),
        ("max_after_hours", "Max after-hours messages",   "after_hours",     "<=", 5),
    ],
    "clickup": [
        ("min_tasks_done",     "Min tasks done",          "tasks_done",     ">=", 5),
        ("min_completion_pct", "Min completion rate (%)", "completion_pct", ">=", 50),
        ("max_blocked",        "Max blocked tasks",       "tasks_blocked",  "<=", 2),
        ("max_overdue",        "Max overdue tasks",       "tasks_overdue",  "<=", 1),
    ],
}
CRITERIA_SETTING_KEY = "criteria"


def default_criteria():
    return {p: dict({"enabled": False}, **{k: d for k, _l, _f, _o, d in rules})
            for p, rules in CRITERIA_RULES.items()}


def criteria_schema():
    return {p: [{"key": k, "label": l, "op": o, "default": d} for k, l, _f, o, d in rules]
            for p, rules in CRITERIA_RULES.items()}


def get_criteria(db):
    """Saved criteria merged over the defaults (so new rules never come back missing)."""
    crit = default_criteria()
    row = db.query(AppSetting).filter_by(key=CRITERIA_SETTING_KEY).one_or_none()
    if row:
        try:
            saved = json.loads(row.value or "{}")
        except ValueError:
            saved = {}
        for p, vals in (saved or {}).items():
            if p in crit and isinstance(vals, dict):
                for k, v in vals.items():
                    if k == "enabled" or k in crit[p]:
                        crit[p][k] = v
    return crit


def save_criteria(db, data):
    """Validate and store criteria. Raises ValueError with a readable message on bad input."""
    clean = {}
    for p, rules in CRITERIA_RULES.items():
        src = (data or {}).get(p) or {}
        entry = {"enabled": bool(src.get("enabled"))}
        for key, label, _f, _o, _d in rules:
            raw = src.get(key)
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                entry[key] = None
                continue
            try:
                val = float(raw)
            except (TypeError, ValueError):
                raise ValueError(f"{p.title()} · {label} must be a number.")
            if val < 0:
                raise ValueError(f"{p.title()} · {label} cannot be negative.")
            if key.endswith("_pct") and val > 100:
                raise ValueError(f"{p.title()} · {label} cannot be above 100.")
            entry[key] = int(val) if val.is_integer() else val
        clean[p] = entry
    row = db.query(AppSetting).filter_by(key=CRITERIA_SETTING_KEY).one_or_none()
    if row is None:
        row = AppSetting(key=CRITERIA_SETTING_KEY)
        db.add(row)
    row.value = json.dumps(clean)
    db.commit()
    return get_criteria(db)


def reset_criteria(db):
    db.query(AppSetting).filter_by(key=CRITERIA_SETTING_KEY).delete(synchronize_session=False)
    db.commit()
    return get_criteria(db)


def _manual_risk(platform, m, c):
    """Share of active rules failed, from ONE platform's own numbers."""
    vals = dict(m)
    t = m.get("tasks", 0) or 0
    vals["completion_pct"] = ((m.get("tasks_done", 0) or 0) / t * 100) if t else None
    checks = []
    for key, _label, field, op, _default in CRITERIA_RULES[platform]:
        thr = c.get(key)
        v = vals.get(field)
        if thr is None or v is None:
            continue
        checks.append(v >= thr if op == ">=" else v <= thr)
    if not checks:
        return 0.0
    return float(round(checks.count(False) / len(checks) * 100))


def _row_metrics(r):
    return {f: (getattr(r, f) or 0) for f in PLATFORM_FIELDS.get(r.platform, [])}


def _row_risk(r, crit):
    """Risk for one snapshot row: manual criteria when switched on, else the stored built-in score."""
    c = (crit or {}).get(r.platform) or {}
    if c.get("enabled") and r.platform != "github":
        return _manual_risk(r.platform, _row_metrics(r), c)
    return float(r.risk_score or 0)

PLATFORM_FIELDS = {
    "jira":    ["tasks", "tasks_done", "tasks_in_progress", "tasks_blocked", "tasks_overdue", "story_points"],
    "github":  ["commits", "prs", "reviews", "issues_resolved"],
    "slack":   ["messages", "blockers_raised", "help_requests", "after_hours"],
    "clickup": ["tasks", "tasks_done", "tasks_in_progress", "tasks_overdue", "tasks_blocked"],
}
PLATFORM_PRIMARY = {"jira": "tasks_done", "github": "commits", "slack": "messages", "clickup": "tasks_done"}


def _platform_risk(platform, m, crit=None):
    """Risk from ONE platform's own numbers (never mixed with other platforms).
    With `crit` and that platform's criteria switched on, the manual rules decide instead."""
    c = (crit or {}).get(platform) or {}
    if c.get("enabled"):
        return _manual_risk(platform, m, c)
    if platform in ("jira", "clickup"):
        t = m.get("tasks", 0) or 0
        if not t:
            return 0.0
        done = m.get("tasks_done", 0) or 0
        risk = ((m.get("tasks_overdue", 0) or 0) / t) * 40 \
             + ((m.get("tasks_blocked", 0) or 0) / t) * 30 \
             + (1 - done / t) * 20
        return float(max(0, min(100, round(risk))))
    if platform == "slack":
        msgs = m.get("messages", 0) or 0
        risk = (m.get("blockers_raised", 0) or 0) * 10 \
             + (((m.get("after_hours", 0) or 0) / msgs) * 30 if msgs else 0)
        return float(max(0, min(100, round(risk))))
    return 0.0


def ingest_platform_rows(db, platform, project, rows):
    """Save ONE platform's rows without touching any other platform.

    rows = [{"name": str, "day": date, <metric columns>...}, ...]
    Re-running is safe: (platform, person, day) is upserted, never duplicated.
    Existing rows are preloaded once and everything is committed once, so
    large date ranges don't do one query + flush per row.
    """
    allowed = set(PLATFORM_FIELDS.get(platform, []))
    valid = [r for r in (rows or [])
             if (r.get("name") or "").strip()
             and r["name"].strip().lower() not in BOT_NAMES]
    if not valid:
        return 0
    lo = min(r["day"] for r in valid)
    hi = max(r["day"] for r in valid)
    existing = {(e.employee_key, e.snapshot_date): e
                for e in db.query(EmployeeSnapshot).filter(
                    EmployeeSnapshot.platform == platform,
                    EmployeeSnapshot.snapshot_date >= lo,
                    EmployeeSnapshot.snapshot_date <= hi)}
    written = 0
    for r in valid:
        name = r["name"].strip()
        k = (_key(name), r["day"])
        row = existing.get(k)
        if row is None:
            row = EmployeeSnapshot(platform=platform, employee_key=k[0],
                                   employee_name=name, snapshot_date=r["day"])
            db.add(row)
            existing[k] = row
        metrics = {f: v for f, v in r.items() if f in allowed}
        risk = _platform_risk(platform, metrics)
        row.project = project or row.project or ""
        for f, v in metrics.items():
            setattr(row, f, v)
        row.risk_score = risk
        row.risk_label = _label_from_risk(risk)
        written += 1
    db.commit()
    return written


def _sum_fields(rows, fields):
    out = {}
    for f in fields:
        v = sum(float(getattr(r, f) or 0) for r in rows)
        out[f] = int(v) if float(v).is_integer() else round(v, 1)
    return out


def _change(cur, prev):
    delta = round(cur - prev, 1) if prev is not None else None
    pct = round((cur - prev) / prev * 100, 1) if prev else None
    return {"current": cur, "previous": prev, "delta": delta, "pct": pct}


def _platform_block(platform, prows, days, today, crit=None):
    fields = PLATFORM_FIELDS[platform]
    primary = PLATFORM_PRIMARY[platform]
    block = {"has_data": bool(prows), "primary": primary, "fields": fields,
             "mode": "activity" if platform == "github" else "snapshot",
             "totals": {f: 0 for f in fields}, "change": None, "compare_label": "",
             "trend": {"labels": [], "values": []}, "people": [],
             "first": None, "last": None}
    if not prows:
        return block

    block["first"] = min(r.snapshot_date for r in prows).isoformat()
    block["last"] = max(r.snapshot_date for r in prows).isoformat()
    window_start = today - timedelta(days=days) if days else None

    if platform == "github":
        cur = [r for r in prows if window_start is None or r.snapshot_date >= window_start]
        n = days or 30
        recent = [r for r in prows if r.snapshot_date >= today - timedelta(days=n)]
        before = [r for r in prows if today - timedelta(days=2 * n) <= r.snapshot_date < today - timedelta(days=n)]
        block["change"] = _change(_sum_fields(recent, [primary])[primary],
                                  _sum_fields(before, [primary])[primary])
        block["compare_label"] = f"last {n}d vs previous {n}d"
        rows_for_people = cur
        block["totals"] = _sum_fields(cur, fields)
    else:
        days_sorted = sorted({r.snapshot_date for r in prows})
        latest_day = days_sorted[-1]
        prev_day = days_sorted[-2] if len(days_sorted) > 1 else None
        latest_rows = [r for r in prows if r.snapshot_date == latest_day]
        prev_rows = [r for r in prows if r.snapshot_date == prev_day] if prev_day else []
        block["totals"] = _sum_fields(latest_rows, fields)
        block["change"] = _change(block["totals"][primary],
                                  _sum_fields(prev_rows, [primary])[primary] if prev_day else None)
        block["compare_label"] = f"{latest_day.isoformat()} vs {prev_day.isoformat()}" if prev_day \
            else "needs a second snapshot day to compare"
        cur = [r for r in prows if window_start is None or r.snapshot_date >= window_start]
        rows_for_people = latest_rows

    by_day = defaultdict(list)
    for r in cur:
        by_day[r.snapshot_date].append(r)
    for d in sorted(by_day):
        block["trend"]["labels"].append(d.isoformat())
        block["trend"]["values"].append(_sum_fields(by_day[d], [primary])[primary])

    people = defaultdict(list)
    for r in rows_for_people:
        people[(r.employee_key, r.employee_name)].append(r)
    out = []
    for (_, name), prs_ in people.items():
        m = _sum_fields(prs_, fields)
        if not any(m.values()):
            continue
        if (crit or {}).get(platform, {}).get("enabled"):
            risk = _platform_risk(platform, m, crit)
        else:
            risk = max(float(r.risk_score or 0) for r in prs_)
        out.append({"name": name, "metrics": m, "risk": risk})
    out.sort(key=lambda p: p["metrics"].get(primary, 0), reverse=True)
    block["people"] = out
    return block


def team_overview(db, days=30):
    today = date.today()
    crit = get_criteria(db)
    start = today - timedelta(days=days) if days else None

    all_rows = [r for r in db.query(EmployeeSnapshot).order_by(EmployeeSnapshot.snapshot_date).all()
                if (r.employee_name or "").strip().lower() not in BOT_NAMES]
    rows = [r for r in all_rows if start is None or r.snapshot_date >= start]

    first_day = start or (min(r.snapshot_date for r in all_rows) if all_rows else today)
    result = {
        "has_data": bool(all_rows),
        "range": {"start": first_day.isoformat(), "end": today.isoformat()},
        "window_days": days or (today - first_day).days,
    }
    if not all_rows:
        return result

    # ---- cross-platform summary: state platforms only (GitHub is dated activity, kept separate) ----
    state_rows = [r for r in rows if r.platform != "github"]
    gh_rows = [r for r in rows if r.platform == "github"]

    latest = {}
    for r in state_rows:
        latest[(r.employee_key, r.platform)] = r

    gh_commits_by_person = defaultdict(int)
    gh_totals = defaultdict(lambda: {f: 0 for f in PLATFORM_FIELDS["github"]})
    gh_active = {}
    for r in gh_rows:
        gh_commits_by_person[r.employee_key] += r.commits or 0
        for f in PLATFORM_FIELDS["github"]:
            gh_totals[r.employee_key][f] += getattr(r, f) or 0
        if (r.commits or 0) + (r.prs or 0) + (r.reviews or 0) + (r.issues_resolved or 0) > 0:
            gh_active[r.employee_key] = r.employee_name

    # Everyone who has real activity on ANY platform. People are matched only by identical name key,
    # never guessed, so a GitHub login and a Jira display name stay separate people.
    people = {}

    def _person(ekey, name):
        return people.setdefault(ekey, {"name": name, "tasks_done": 0, "commits": 0, "messages": 0,
                                        "jira_done": 0, "jira_tasks": 0, "clickup_done": 0, "clickup_tasks": 0,
                                        "risk": None, "clickup_risk": None,
                                        "risk_by_platform": {}, "platforms": []})

    for (ekey, platform), r in latest.items():
        p = _person(ekey, r.employee_name)
        p["tasks_done"] += r.tasks_done or 0          # kept for older callers; the table uses the split fields
        p["messages"] += r.messages or 0
        if platform == "jira":
            p["jira_done"] += r.tasks_done or 0
            p["jira_tasks"] += r.tasks or 0
        elif platform == "clickup":
            p["clickup_done"] += r.tasks_done or 0
            p["clickup_tasks"] += r.tasks or 0
        r_score = _row_risk(r, crit)
        p["risk_by_platform"][platform] = r_score
        if platform == "clickup":
            p["clickup_risk"] = r_score                 # ClickUp is judged on its own, never mixed in
        else:
            p["risk"] = max(p["risk"] or 0.0, r_score)  # overall classification = Jira + Slack only
        if platform not in p["platforms"]:
            p["platforms"].append(platform)
    for ekey, name in gh_active.items():
        p = _person(ekey, name)
        p["commits"] = gh_commits_by_person[ekey]
        p["platforms"].append("github")
        if crit["github"].get("enabled"):                # GitHub joins the classification only when you set rules for it
            g_risk = _manual_risk("github", gh_totals[ekey], crit["github"])
            p["risk_by_platform"]["github"] = g_risk
            p["risk"] = max(p["risk"] or 0.0, g_risk)

    employees = []
    for p in people.values():
        p["label"] = _label_from_risk(p["risk"]) if p["risk"] is not None else "Activity only"
        p["clickup_label"] = _label_from_risk(p["clickup_risk"]) if p["clickup_risk"] is not None else None
        employees.append(p)
    employees.sort(key=lambda e: (e["risk"] is not None, e["risk"] or 0), reverse=True)

    totals = {
        "employees": len(employees),
        "high_performers": sum(1 for e in employees if e["label"] == "High Performer"),
        "on_track": sum(1 for e in employees if e["label"] == "On Track"),
        "at_risk": sum(1 for e in employees if e["label"] == "At Risk"),
        "activity_only": sum(1 for e in employees if e["label"] == "Activity only"),
        "clickup": {  # ClickUp's own classification counts, separate from the cards above
            "high_performers": sum(1 for e in employees if e["clickup_label"] == "High Performer"),
            "on_track": sum(1 for e in employees if e["clickup_label"] == "On Track"),
            "at_risk": sum(1 for e in employees if e["clickup_label"] == "At Risk"),
        },
    }

    per_day = defaultdict(dict)
    for r in state_rows:
        d = per_day[r.snapshot_date].setdefault(r.employee_key, {"risk": 0.0, "work": 0})
        d["risk"] = max(d["risk"], _row_risk(r, crit))
        d["work"] += r.tasks_done or 0
    gh_by_day = defaultdict(int)
    for r in gh_rows:
        gh_by_day[r.snapshot_date] += r.commits or 0
    days_sorted = sorted(set(per_day) | set(gh_by_day))
    trend = {
        "labels": [d.isoformat() for d in days_sorted],
        "risk": [round(sum(v["risk"] for v in per_day[d].values()) / len(per_day[d]), 1) if per_day.get(d) else None
                 for d in days_sorted],
        "throughput": [sum(v["work"] for v in per_day.get(d, {}).values()) + gh_by_day.get(d, 0)
                       for d in days_sorted],
    }

    weeks = defaultdict(dict)
    for r in state_rows:
        monday = r.snapshot_date - timedelta(days=r.snapshot_date.weekday())
        weeks[monday][(r.employee_key, r.platform)] = r
    gh_weeks = defaultdict(int)
    for r in gh_rows:
        gh_weeks[r.snapshot_date - timedelta(days=r.snapshot_date.weekday())] += r.commits or 0
    week_keys = sorted(set(weeks) | set(gh_weeks))
    weekly = {"labels": [w.isoformat() for w in week_keys],
              "tasks_done": [], "commits": [], "messages": [], "risk": []}
    for w in week_keys:
        snaps = list(weeks.get(w, {}).values())
        weekly["tasks_done"].append(sum(s.tasks_done or 0 for s in snaps))
        weekly["commits"].append(gh_weeks.get(w, 0))
        weekly["messages"].append(sum(s.messages or 0 for s in snaps))
        risks = [_row_risk(s, crit) for s in snaps]
        weekly["risk"].append(round(sum(risks) / len(risks), 1) if risks else 0)

    platform_contribution = {"jira": 0, "github": sum(gh_commits_by_person.values()), "slack": 0, "clickup": 0}
    for (_, platform), r in latest.items():
        if platform == "jira":
            platform_contribution["jira"] += r.tasks_done or 0
        elif platform == "slack":
            platform_contribution["slack"] += r.messages or 0
        elif platform == "clickup":
            platform_contribution["clickup"] += r.tasks_done or 0

    now = datetime.utcnow()
    meetings = (db.query(MeetingSnapshot)
                .filter(MeetingSnapshot.starts_at >= now - timedelta(days=7))
                .order_by(MeetingSnapshot.starts_at).limit(10).all())

    platforms = {p: _platform_block(p, [r for r in all_rows if r.platform == p], days, today, crit)
                 for p in ("jira", "github", "slack", "clickup")}

    result.update({
        "totals": totals,
        "trend": trend,
        "weekly": weekly,
        "platform_contribution": platform_contribution,
        "platforms": platforms,
        "employees": employees,
        "upcoming_meetings": [{
            "title": m.title, "starts_at": m.starts_at.isoformat(),
            "organizer": m.organizer, "attendees": m.attendees, "channel": m.channel,
        } for m in meetings],
    })
    return result


# ==========================================
# PERIOD-OVER-PERIOD COMPARISON
# "This period" vs "previous period" for every person, with a ready-made report.
#
# How each platform is read (it follows how the data is stored):
#   github  -> dated activity: commits/PRs/reviews/issues are summed inside each period
#   jira / clickup -> running total of done tasks per snapshot: work in a period is the
#                     change between the snapshot at its end and the one at its start
#   slack   -> the latest snapshot saved inside the period (counts are per snapshot window)
# A platform with too few snapshots to measure a period is reported as "unknown", never as zero.
# ==========================================
MIN_ACTIVITY = 3.0          # activity score below this counts as "little or no work"

CMP_METRICS = {
    # platform: [(key, label, direction)]   direction: up = more is better, down = less is better
    "github":  [("commits", "commits", "up"), ("prs", "pull requests", "up"),
                ("reviews", "code reviews", "up"), ("issues_resolved", "issues resolved", "up")],
    "jira":    [("done", "tasks done", "up"), ("in_progress", "tasks in progress", "neutral"),
                ("open_overdue", "overdue tasks", "down"), ("blocked", "blocked tasks", "down")],
    "clickup": [("done", "tasks done", "up"), ("in_progress", "tasks in progress", "neutral"),
                ("open_overdue", "overdue tasks", "down"), ("blocked", "blocked tasks", "down")],
    "slack":   [("messages", "messages", "up"), ("blockers_raised", "blockers raised", "down"),
                ("help_requests", "help requests", "neutral"), ("after_hours", "after-hours messages", "down")],
}
CMP_PLATFORM_LABEL = {"github": "GitHub", "jira": "Jira", "clickup": "ClickUp", "slack": "Slack"}

# ==========================================
# PERFORMANCE PREDICTION (based on admin criteria)
# Projects each person's numbers over the NEXT period (same length as the window)
# and checks the projection against the rules the admin switched on in Settings > Criteria.
#   github        -> dated activity: 70% recent-half pace + 30% whole-window pace
#   jira/clickup  -> snapshot trend per day (damped for state counts like blocked/overdue)
#   slack         -> average of the last 3 snapshots
# Platforms whose criteria are OFF are not predicted.
# ==========================================
PREDICT_CUMULATIVE = {"tasks", "tasks_done", "story_points"}   # grow over time; the rest are "state"


def _project_person_platform(platform, rows, days, today):
    """-> (projected metrics dict, data_points) or (None, n) when there is not enough data."""
    n = days or 30
    fields = PLATFORM_FIELDS[platform]
    rows = sorted([r for r in rows if r.snapshot_date >= today - timedelta(days=n)],
                  key=lambda r: r.snapshot_date)
    if not rows:
        return None, 0

    if platform == "github":
        mid = today - timedelta(days=n / 2)
        proj = {}
        for f in fields:
            recent = sum(getattr(r, f) or 0 for r in rows if r.snapshot_date >= mid)
            total = sum(getattr(r, f) or 0 for r in rows)
            rate = 0.7 * (recent / (n / 2)) + 0.3 * (total / n)
            proj[f] = round(rate * n)
        return proj, len(rows)

    if platform == "slack":
        last = rows[-3:]
        return {f: round(sum(getattr(r, f) or 0 for r in last) / len(last), 1) for f in fields}, len(rows)

    # jira / clickup: snapshot state
    last = rows[-1]
    if len(rows) < 2:
        return {f: float(getattr(last, f) or 0) for f in fields}, 1
    first = rows[0]
    span = max((last.snapshot_date - first.snapshot_date).days, 1)
    proj = {}
    for f in fields:
        a, b = float(getattr(first, f) or 0), float(getattr(last, f) or 0)
        slope = (b - a) / span
        damp = 1.0 if f in PREDICT_CUMULATIVE else 0.5
        proj[f] = round(max(0.0, b + slope * n * damp), 1)
    proj["tasks"] = max(proj.get("tasks", 0), proj.get("tasks_done", 0))   # done can never exceed total
    return proj, len(rows)


def predict_performance(db, days=30, platforms=None):
    """Forecast next-period performance per person against the admin's criteria."""
    today = date.today()
    n = days or 30
    crit = get_criteria(db)
    active = [p for p in CRITERIA_RULES if crit[p].get("enabled") and (not platforms or p in platforms)]
    out = {"enabled": bool(active), "platforms": active, "horizon_days": n, "people": [],
           "summary": {"High Performer": 0, "On Track": 0, "At Risk": 0, "total": 0}}
    if not active:
        out["note"] = "No platform has manual criteria switched on (Settings > Criteria), so nothing can be predicted."
        return out

    rows = [r for r in db.query(EmployeeSnapshot).filter(EmployeeSnapshot.platform.in_(active))
            .order_by(EmployeeSnapshot.snapshot_date).all()
            if (r.employee_name or "").strip().lower() not in BOT_NAMES]
    grouped = defaultdict(lambda: defaultdict(list))
    names = {}
    for r in rows:
        grouped[r.employee_key][r.platform].append(r)
        names[r.employee_key] = r.employee_name

    for ekey, per_platform in grouped.items():
        plats, risks = [], []
        for platform, prows in per_platform.items():
            proj, points = _project_person_platform(platform, prows, days, today)
            if proj is None:
                continue
            current = _row_metrics(prows[-1]) if platform != "github" else \
                _sum_fields([r for r in prows if r.snapshot_date >= today - timedelta(days=n)],
                            PLATFORM_FIELDS["github"])
            c = crit[platform]
            risk = _manual_risk(platform, proj, c)
            vals = dict(proj)
            t = proj.get("tasks", 0) or 0
            vals["completion_pct"] = (proj.get("tasks_done", 0) / t * 100) if t else None
            rules = []
            for key, label, field, op, _d in CRITERIA_RULES[platform]:
                thr = c.get(key)
                v = vals.get(field)
                if thr is None or v is None:
                    continue
                ok = v >= thr if op == ">=" else v <= thr
                rules.append({"rule": label, "op": op, "threshold": thr, "current": current.get(field),
                              "projected": round(v, 1), "pass": bool(ok)})
            if not rules:
                continue
            confidence = "high" if points >= 6 else "medium" if points >= 3 else "low"
            plats.append({"platform": platform, "predicted_risk": risk, "confidence": confidence,
                          "data_points": points, "rules": rules,
                          "will_fail": [r["rule"] for r in rules if not r["pass"]]})
            risks.append(risk)
        if not plats:
            continue
        overall = max(risks)
        label = _label_from_risk(overall)
        out["people"].append({"key": ekey, "name": names[ekey], "predicted_risk": overall,
                              "predicted_label": label, "platforms": plats})
        out["summary"][label] += 1
    out["people"].sort(key=lambda p: p["predicted_risk"], reverse=True)
    out["summary"]["total"] = len(out["people"])
    return out

def _last_on_or_before(rows, day):
    found = None
    for r in rows:                      # rows are sorted by snapshot_date
        if r.snapshot_date <= day:
            found = r
        else:
            break
    return found


def _gh_period(rows, lo, hi):
    sel = [r for r in rows if lo < r.snapshot_date <= hi]
    return {f: int(sum(getattr(r, f) or 0 for r in sel)) for f in PLATFORM_FIELDS["github"]}


def _task_period(rows, lo, hi):
    """Work done between two snapshot dates. None = not enough snapshots to know."""
    end = _last_on_or_before(rows, hi)
    start = _last_on_or_before(rows, lo)
    if start is None:
        # No snapshot before the period: use the first snapshot inside it as the baseline,
        # but only when the period holds at least two snapshots.
        inside = [r for r in rows if lo < r.snapshot_date <= hi]
        if len(inside) >= 2:
            start = inside[0]
    if end is None or start is None or end.snapshot_date <= lo or end.snapshot_date <= start.snapshot_date:
        return None
    return {"done": max(0, int(end.tasks_done or 0) - int(start.tasks_done or 0)),
            "in_progress": int(end.tasks_in_progress or 0),
            "open_overdue": int(end.tasks_overdue or 0),
            "blocked": int(end.tasks_blocked or 0)}


def _task_state(rows, lo, hi):
    """Custom-date mode for Jira/ClickUp: the saved snapshot state inside the period
    (cumulative tasks done at the latest snapshot in the range). None = no snapshot in it."""
    inside = [r for r in rows if lo < r.snapshot_date <= hi]
    if not inside:
        return None
    r = inside[-1]
    return {"done": int(r.tasks_done or 0), "in_progress": int(r.tasks_in_progress or 0),
            "open_overdue": int(r.tasks_overdue or 0), "blocked": int(r.tasks_blocked or 0)}


def _slack_period(rows, lo, hi):
    sel = [r for r in rows if lo < r.snapshot_date <= hi]
    if not sel:
        return None
    r = sel[-1]
    return {"messages": int(r.messages or 0), "blockers_raised": int(r.blockers_raised or 0),
            "help_requests": int(r.help_requests or 0), "after_hours": int(r.after_hours or 0)}


def _activity_score(per):
    s = 0.0
    gh, jr, cu, sl = per.get("github"), per.get("jira"), per.get("clickup"), per.get("slack")
    if gh:
        s += gh["commits"] + 3 * gh["prs"] + 2 * gh["reviews"] + 2 * gh["issues_resolved"]
    if jr:
        s += 2 * jr["done"]
    if cu:
        s += 2 * cu["done"]
    if sl:
        s += 0.2 * sl["messages"]
    return round(s, 1)


def _issue_count(per):
    n = 0
    for p in ("jira", "clickup"):
        if per.get(p):
            n += per[p]["open_overdue"] + per[p]["blocked"]
    if per.get("slack"):
        n += per["slack"]["blockers_raised"]
    return n


# Metrics the comparison can be narrowed to. "parts" = (platform, key inside that platform's period data).
# direction: "up" = more is better, "down" = less is better (a rise is then shown as worse).
COMPARE_METRICS = {
    "activity":        {"label": "Activity score", "direction": "up", "parts": None},
    "commits":         {"label": "Commits", "direction": "up", "parts": [("github", "commits")]},
    "prs":             {"label": "Pull requests", "direction": "up", "parts": [("github", "prs")]},
    "reviews":         {"label": "Code reviews", "direction": "up", "parts": [("github", "reviews")]},
    "issues_resolved": {"label": "Issues resolved", "direction": "up", "parts": [("github", "issues_resolved")]},
    "tasks_done":      {"label": "Tasks done", "direction": "up", "parts": [("jira", "done"), ("clickup", "done")]},
    "in_progress":     {"label": "Tasks in progress", "direction": "up",
                        "parts": [("jira", "in_progress"), ("clickup", "in_progress")]},
    "overdue":         {"label": "Overdue tasks", "direction": "down",
                        "parts": [("jira", "open_overdue"), ("clickup", "open_overdue")]},
    "blocked":         {"label": "Blocked tasks", "direction": "down",
                        "parts": [("jira", "blocked"), ("clickup", "blocked")]},
    "messages":        {"label": "Slack messages", "direction": "up", "parts": [("slack", "messages")]},
    "blockers_raised": {"label": "Blockers raised", "direction": "down", "parts": [("slack", "blockers_raised")]},
    "help_requests":   {"label": "Help requests", "direction": "up", "parts": [("slack", "help_requests")]},
    "after_hours":     {"label": "After-hours messages", "direction": "down", "parts": [("slack", "after_hours")]},
    "issues":          {"label": "Open issues (blocked + overdue + blockers)", "direction": "down",
                        "parts": [("jira", "open_overdue"), ("jira", "blocked"), ("clickup", "open_overdue"),
                                  ("clickup", "blocked"), ("slack", "blockers_raised")]},
}


def _metric_value(per, metric):
    """(value, known) for the chosen metric. known=False means no platform could be measured."""
    spec = COMPARE_METRICS.get(metric) or COMPARE_METRICS["activity"]
    if spec["parts"] is None:
        return _activity_score(per), any(v is not None for v in per.values())
    total, known = 0.0, False
    for platform, key in spec["parts"]:
        d = per.get(platform)
        if d is None:
            continue
        known = True
        total += d.get(key, 0) or 0
    return round(total, 1), known


def _classify_metric(prev, cur, prev_known, cur_known, direction, min_a):
    if direction != "down":
        return _classify_change(prev, cur, prev_known, cur_known, min_a)
    if not prev_known and not cur_known:
        return "no_data"
    if not cur_known:
        return "missing_current"
    if not prev_known:
        return "no_baseline"
    if cur >= 1 and cur >= 1.4 * prev:
        return "declined"            # got worse
    if prev >= 1 and cur <= 0.6 * prev:
        return "improved"            # got better
    if prev < 1 and cur < 1:
        return "inactive"
    return "steady"


def _metric_tag(cat, direction, recovered):
    if direction == "down":
        return {"declined": "Worse", "improved": "Better"}.get(cat, "")
    return {"stopped": "No activity now", "declined": "Dropped",
            "improved": "Back to work" if recovered else "Improved"}.get(cat, "")


def _headline_metric(cat, name, label, prev, cur, direction):
    lab = label.lower()
    if cat == "missing_current":
        return f"{name} has no snapshot data for this period yet, so {lab} cannot be measured."
    if cat == "no_baseline":
        return f"{name} has no earlier data to compare {lab} against yet (this period: {cur})."
    if cat == "no_data":
        return f"{name} has no comparable {lab} data."
    if direction == "down":
        if cat == "declined":
            return f"{name}'s {lab} got worse, from {prev} to {cur}."
        if cat == "improved":
            return f"{name}'s {lab} improved, from {prev} to {cur}."
        if cat == "inactive":
            return f"{name} has no {lab} in either period."
        return f"{name}'s {lab} is steady ({prev} then {cur})."
    if cat == "stopped":
        return f"{name} had {prev} {lab} in the previous period and none this period."
    if cat == "declined":
        return f"{name}'s {lab} dropped sharply, from {prev} to {cur}."
    if cat == "improved":
        return f"{name}'s {lab} grew from {prev} to {cur}."
    if cat == "inactive":
        return f"{name} shows little or no {lab} in both periods ({prev} then {cur})."
    return f"{name}'s {lab} is steady ({prev} then {cur})."


def _classify_change(prev, cur, prev_known, cur_known, min_a):
    if not prev_known and not cur_known:
        return "no_data"
    if not cur_known:
        return "missing_current"
    if not prev_known:
        return "no_baseline"
    if prev >= min_a and cur <= 0.1 * prev:
        return "stopped"
    if prev >= min_a and cur <= 0.6 * prev:
        return "declined"
    if cur >= min_a and cur >= 1.4 * prev:
        return "improved"
    if cur < min_a and prev < min_a:
        return "inactive"
    return "steady"


def _build_changes(per_prev, per_cur):
    """Flat, ordered list of metric changes (and notes for platforms we cannot measure)."""
    changes, gaps = [], []
    for platform, metrics in CMP_METRICS.items():
        if platform not in per_prev and platform not in per_cur:
            continue
        a, b = per_prev.get(platform), per_cur.get(platform)
        if a is None or b is None:
            side = "previous period" if a is None else "this period"
            if a is None and b is None:
                side = "either period"
            gaps.append({"platform": platform,
                         "text": f"{CMP_PLATFORM_LABEL[platform]}: not enough snapshots to measure {side}."})
            continue
        for key, label, direction in metrics:
            pv, cv = a.get(key, 0), b.get(key, 0)
            if pv == 0 and cv == 0:
                continue
            delta = cv - pv
            good = None
            if direction == "up" and delta != 0:
                good = delta > 0
            elif direction == "down" and delta != 0:
                good = delta < 0
            changes.append({"platform": platform, "metric": key, "label": label,
                            "previous": pv, "current": cv, "delta": delta, "good": good})
    return changes, gaps


def _headline(cat, name, prev, cur, recovered):
    if cat == "stopped":
        return f"{name} was active in the previous period (score {prev}) but shows no activity this period."
    if cat == "declined":
        return f"{name}'s activity dropped sharply, from a score of {prev} to {cur}."
    if cat == "improved" and recovered:
        return (f"{name} had little or no activity in the previous period (score {prev}) "
                f"and is working hard this period (score {cur}).")
    if cat == "improved":
        return f"{name}'s activity grew from a score of {prev} to {cur}."
    if cat == "steady":
        return f"{name}'s activity is steady (score {prev} then {cur})."
    if cat == "inactive":
        return f"{name} shows little or no activity in both periods (score {prev} then {cur})."
    if cat == "missing_current":
        return f"{name} has no snapshot data for this period yet, so this period cannot be measured."
    if cat == "no_baseline":
        return f"{name} has no earlier data to compare against yet (this period score {cur})."
    return f"{name} has no comparable data."


def build_comparison_report(p, meta):
    """Plain-Markdown report for one person. Facts only; causes are phrased as questions."""
    cp, pp = meta["current"], meta["previous"]
    cat, name = p["category"], p["name"]
    label = meta.get("metric_label") or "Activity score"
    if meta.get("metric_direction") == "down":
        return _report_lower_is_better(p, meta)
    out = ["### Summary", p["headline"]]
    pct = f" ({p['pct']:+}%)" if p.get("pct") is not None else ""
    out.append(f"- {label}: **{p['score_previous']}** (previous: {pp['start']} to {pp['end']}) "
               f"→ **{p['score_current']}** (this period: {cp['start']} to {cp['end']}), "
               f"change {p['delta']:+}{pct}")
    out.append(f"- Platforms tracked: {', '.join(CMP_PLATFORM_LABEL.get(x, x) for x in p['platforms']) or 'none'}")

    out.append("\n### What changed")
    by_platform = {}
    for c in p["changes"]:
        by_platform.setdefault(c["platform"], []).append(c)
    if by_platform:
        for platform, items in by_platform.items():
            parts = [f"{c['label']} {c['previous']} → {c['current']} ({c['delta']:+})" for c in items]
            out.append(f"- **{CMP_PLATFORM_LABEL[platform]}**: " + "; ".join(parts))
    else:
        out.append("- No measurable activity in either period.")
    for g in p["gaps"]:
        out.append(f"- {g['text']}")

    out.append("\n### Issues and risk signals")
    ip, ic = p["issues_previous"], p["issues_current"]
    out.append(f"- Blocked, overdue and blocker items: {ip} previous → {ic} this period.")
    after = [c for c in p["changes"] if c["metric"] == "after_hours" and c["current"] > 0]
    if after:
        out.append(f"- After-hours Slack messages: {after[0]['previous']} → {after[0]['current']}. "
                   "Check this is not a sign of overload.")
    if cat in ("stopped", "declined") and ic > 0:
        out.append("- Open issues remain while activity fell, so they may stay unresolved.")
    if cat == "improved" and p.get("recovered") and ip > 0 and ic < ip:
        out.append("- Issues were present last period and have reduced.")
    if cat == "improved" and p.get("recovered") and ip > 0 and ic >= ip:
        out.append("- Issues from last period are still there even though activity went up.")

    out.append("\n### Questions to ask (these are not conclusions)")
    if cat in ("stopped", "declined"):
        out += ["- Was the person on leave, on a holiday, or pulled onto work that is not tracked here?",
                "- Is something blocking them (access, review, a dependency, unclear tasks)?",
                "- Do their accounts match across Jira, GitHub, Slack and ClickUp? A different name can look like no work."]
    elif cat == "improved" and p.get("recovered"):
        out += ["- What changed: were they unblocked, newly assigned, or back from leave?",
                "- Were the issues from last period actually solved, or is this a short burst?"]
    elif cat == "improved":
        out += ["- Is the extra output sustainable, or driven by a deadline?"]
    elif cat == "inactive":
        out += ["- Do they have work assigned and linked to the tracked projects?"]
    elif cat in ("missing_current", "no_baseline"):
        out += ["- Run Snapshot Now (and Save ClickUp) regularly so every period has data."]
    else:
        out += ["- Nothing unusual. Keep monitoring."]

    out.append("\n### Recommended actions")
    if cat == "stopped":
        out += ["- Hold a check-in within the next few days and ask what happened.",
                "- Review their open and overdue tasks and reassign anything time-critical.",
                "- Check again next period to see whether activity resumes."]
    elif cat == "declined":
        out += ["- Have a 1:1 about the reduced output and any blockers.",
                "- Rebalance or unblock their open tasks if they are at risk."]
    elif cat == "improved" and p.get("recovered"):
        out += ["- Acknowledge the turnaround; it matters most after a weak period.",
                "- Ask what unblocked them so it can help others.",
                "- Check after-hours work and workload so the pace stays healthy.",
                "- Compare again next period to confirm it holds."]
    elif cat == "improved":
        out += ["- Recognise the improvement and keep the workload sustainable."]
    elif cat == "inactive":
        out += ["- Confirm their assignments and whether their work is tracked in these tools."]
    elif cat in ("missing_current", "no_baseline"):
        out += ["- Capture a snapshot now, then compare again."]
    else:
        out += ["- No action needed."]

    if meta.get("metric", "activity") == "activity":
        out.append(f"\n_Activity score = commits + 3×PRs + 2×reviews + 2×issues resolved + 2×tasks done "
                   f"(Jira and ClickUp) + 0.2×Slack messages. Below {meta['min_activity']} counts as little or no work._")
    else:
        out.append(f"\n_Compared metric: {label}. Only this metric decides the category above._")
    return "\n".join(out)


def _report_lower_is_better(p, meta):
    """Report for metrics where a lower number is better (overdue, blocked, blockers, after-hours)."""
    cp, pp = meta["current"], meta["previous"]
    cat, label = p["category"], meta.get("metric_label") or "metric"
    pct = f" ({p['pct']:+}%)" if p.get("pct") is not None else ""
    out = ["### Summary", p["headline"],
           f"- {label}: **{p['score_previous']}** (previous: {pp['start']} to {pp['end']}) "
           f"→ **{p['score_current']}** (this period: {cp['start']} to {cp['end']}), change {p['delta']:+}{pct}",
           f"- Platforms tracked: {', '.join(CMP_PLATFORM_LABEL.get(x, x) for x in p['platforms']) or 'none'}",
           "\n### What changed"]
    if p["changes"]:
        for c in p["changes"]:
            out.append(f"- {CMP_PLATFORM_LABEL[c['platform']]}: {c['label']} {c['previous']} → {c['current']} ({c['delta']:+})")
    else:
        out.append("- Nothing measurable in either period.")
    for g in p["gaps"]:
        out.append(f"- {g['text']}")
    out.append("\n### Questions to ask (these are not conclusions)")
    if cat == "declined":
        out += ["- What is behind the increase (new scope, a dependency, a stuck review, leave)?",
                "- Is the person getting the support or access they need?"]
    elif cat == "improved":
        out += ["- What was resolved, and can the same approach help others?"]
    elif cat in ("missing_current", "no_baseline"):
        out += ["- Run Snapshot Now regularly so every period has data."]
    else:
        out += ["- Nothing unusual. Keep monitoring."]
    out.append("\n### Recommended actions")
    if cat == "declined":
        out += ["- Review the items behind the increase and unblock or reassign the time-critical ones.",
                "- Check again next period."]
    elif cat == "improved":
        out += ["- Acknowledge the improvement and check it holds next period."]
    elif cat in ("missing_current", "no_baseline"):
        out += ["- Capture a snapshot now, then compare again."]
    else:
        out += ["- No action needed."]
    out.append(f"\n_Compared metric: {label} (lower is better)._")
    return "\n".join(out)


def compare_periods(db, days=7, min_activity=MIN_ACTIVITY,
                    cur_start=None, cur_end=None, prev_start=None, prev_end=None,
                    employee=None, project=None, platform=None, metric="activity"):
    """Compare every person's activity between two periods.

    Default: the last `days` days against the `days` before.
    Custom: pass all four dates (datetime.date, both ends inclusive) to compare ANY two ranges,
    e.g. a snapshot taken last week against one taken today.
    """
    today = date.today()
    custom = all([cur_start, cur_end, prev_start, prev_end])
    if custom:
        n = max(1, (cur_end - cur_start).days + 1)
        mid = cur_start - timedelta(days=1)          # lower bound of "this period" (exclusive)
        hi_cur = cur_end
        lo_prev = prev_start - timedelta(days=1)     # lower bound of "previous period" (exclusive)
        hi_prev = prev_end
    else:
        n = max(1, int(days or 7))
        mid = today - timedelta(days=n)
        hi_cur = today
        lo_prev = today - timedelta(days=2 * n)
        hi_prev = mid
    if metric not in COMPARE_METRICS:
        metric = "activity"
    spec = COMPARE_METRICS[metric]
    direction = spec["direction"]
    min_a = min_activity if metric == "activity" else 1.0
    meta = {
        "days": n, "min_activity": min_activity, "custom": custom,
        "current": {"start": (mid + timedelta(days=1)).isoformat(), "end": hi_cur.isoformat()},
        "previous": {"start": (lo_prev + timedelta(days=1)).isoformat(), "end": hi_prev.isoformat()},
        "metric": metric, "metric_label": spec["label"], "metric_direction": direction,
        "filters": {"employee": employee, "project": project, "platform": platform},
    }

    # Dropdown options come from ALL saved data, so narrowing a filter never empties the other lists.
    opt_employees, opt_projects = {}, set()
    for ekey, ename, proj in db.query(EmployeeSnapshot.employee_key, EmployeeSnapshot.employee_name,
                                      EmployeeSnapshot.project).distinct().all():
        if (ename or "").strip().lower() in BOT_NAMES:
            continue
        opt_employees[ekey] = ename
        if proj:
            opt_projects.add(proj)
    options = {"employees": sorted(({"key": k, "name": v} for k, v in opt_employees.items()),
                                   key=lambda e: e["name"].lower()),
               "projects": sorted(opt_projects, key=str.lower)}

    q = db.query(EmployeeSnapshot).filter(EmployeeSnapshot.snapshot_date <= max(hi_cur, hi_prev))
    if platform:
        q = q.filter(EmployeeSnapshot.platform == platform)
    if project:
        q = q.filter(EmployeeSnapshot.project == project)
    if employee:
        q = q.filter(EmployeeSnapshot.employee_key == employee)
    rows = q.order_by(EmployeeSnapshot.snapshot_date).all()
    people = {}
    for r in rows:
        if (r.employee_name or "").strip().lower() in BOT_NAMES:
            continue
        p = people.setdefault(r.employee_key, {"name": r.employee_name, "rows": defaultdict(list)})
        p["rows"][r.platform].append(r)
        p["name"] = r.employee_name

    result = {"has_data": bool(people), "any_data": bool(opt_employees), "meta": meta, "options": options,
              "summary": {k: 0 for k in ("total", "dropped", "improved", "steady",
                                         "inactive", "needs_snapshot")},
              "dropped": [], "improved": [], "steady": [], "inactive": [], "needs_snapshot": []}
    avail = defaultdict(set)
    for r in rows:
        if (r.employee_name or "").strip().lower() not in BOT_NAMES:
            avail[r.platform].add(r.snapshot_date.isoformat())
    result["available_days"] = {pl: sorted(v) for pl, v in avail.items() if pl != "github"}
    if "github" in avail:
        g = sorted(avail["github"])
        result["github_range"] = {"first": g[0], "last": g[-1]}
    if not people:
        return result

    def measure(prows, lo, hi):
        per = {}
        for platform, plist in prows.items():
            if platform == "github":
                per[platform] = _gh_period(plist, lo, hi)
            elif platform in ("jira", "clickup"):
                per[platform] = (_task_state if custom else _task_period)(plist, lo, hi)
            elif platform == "slack":
                per[platform] = _slack_period(plist, lo, hi)
        return per

    for ekey, info in people.items():
        per_cur = measure(info["rows"], mid, hi_cur)
        per_prev = measure(info["rows"], lo_prev, hi_prev)
        sc, cur_known = _metric_value(per_cur, metric)
        sp, prev_known = _metric_value(per_prev, metric)
        cat = _classify_metric(sp, sc, prev_known, cur_known, direction, min_a)
        recovered = metric == "activity" and cat == "improved" and sp < min_activity
        changes, gaps = _build_changes(per_prev, per_cur)
        if spec["parts"] is not None:      # a single metric: only show the rows that make it up
            wanted = set(spec["parts"])
            changes = [c for c in changes if (c["platform"], c["metric"]) in wanted]
            gaps = [g for g in gaps if g["platform"] in {pl for pl, _ in spec["parts"]}]
        if custom:
            for c in changes:
                if c["platform"] in ("jira", "clickup") and c["metric"] == "done":
                    c["label"] = "tasks done (total at snapshot)"
        delta = round(sc - sp, 1)
        person = {
            "key": ekey, "name": info["name"], "platforms": sorted(info["rows"].keys()),
            "category": cat, "recovered": recovered,
            "score_previous": sp, "score_current": sc, "delta": delta,
            "pct": round(delta / sp * 100, 1) if sp else None,
            "issues_previous": _issue_count(per_prev), "issues_current": _issue_count(per_cur),
            "changes": changes, "gaps": gaps,
            "headline": (_headline(cat, info["name"], sp, sc, recovered) if metric == "activity"
                         else _headline_metric(cat, info["name"], spec["label"], sp, sc, direction)),
            "tag": _metric_tag(cat, direction, recovered),
        }
        person["report_md"] = build_comparison_report(person, meta)

        if cat in ("stopped", "declined"):
            result["dropped"].append(person)
        elif cat == "improved":
            result["improved"].append(person)
        elif cat == "steady":
            result["steady"].append(person)
        elif cat == "inactive":
            result["inactive"].append(person)
        else:
            result["needs_snapshot"].append(person)

    sign = -1 if direction == "down" else 1                             # for "lower is better", a rise is the bad one
    result["dropped"].sort(key=lambda p: sign * p["delta"])             # worst change first
    result["improved"].sort(key=lambda p: sign * p["delta"], reverse=True)   # best change first
    for k in ("steady", "inactive", "needs_snapshot"):
        result[k].sort(key=lambda p: p["name"].lower())
    s = result["summary"]
    for k in ("dropped", "improved", "steady", "inactive", "needs_snapshot"):
        s[k] = len(result[k])
    s["total"] = len(people)
    return result


# ==========================================
# LEGACY ENTRY POINT (kept for backwards compat with old app.py calls)
# ==========================================
def ingest_merged_bundle(db, bundle, day):
    """Legacy compatibility: writes to the daily trend cache only.
    The new Save Report pipeline uses ingest_report_run() instead."""
    project = ((bundle.get("project") or {}).get("name")) or ""
    loaded = bundle.get("sources_loaded") or {}
    written = 0
    for e in bundle.get("employees") or []:
        name = e.get("name") or "unknown"
        risk = float(e.get("risk") or 0)
        label = e.get("riskLabel") or _label_from_risk(risk)
        j, g, s = e.get("jira") or {}, e.get("github") or {}, e.get("slack") or {}
        if loaded.get("jira"):
            _upsert_trend(db, "jira", name, day, project,
                          tasks=j.get("tasks", 0), tasks_done=j.get("done", 0),
                          tasks_in_progress=j.get("in_progress", 0), tasks_blocked=j.get("blocked", 0),
                          tasks_overdue=j.get("overdue", 0),
                          story_points=float(j.get("sp", 0) or 0),
                          risk_score=risk, risk_label=label)
            written += 1
        if loaded.get("github"):
            _upsert_trend(db, "github", name, day, project,
                          commits=g.get("commits", 0), prs=g.get("prs", 0),
                          reviews=g.get("reviews", 0), issues_resolved=g.get("issues_resolved", 0),
                          risk_score=risk, risk_label=label)
            written += 1
        if loaded.get("slack"):
            _upsert_trend(db, "slack", name, day, project,
                          messages=s.get("messages", 0), blockers_raised=s.get("blockers", 0),
                          help_requests=s.get("help", 0), after_hours=s.get("after_hours", 0),
                          risk_score=risk, risk_label=label)
            written += 1
    db.commit()
    return written


def record_meeting(db, title, starts_at, organizer="", attendees=0, channel=""):
    if starts_at.tzinfo is not None:
        starts_at = starts_at.astimezone(tz=None).replace(tzinfo=None)
    row = db.query(MeetingSnapshot).filter_by(title=title, starts_at=starts_at).one_or_none()
    if row is None:
        row = MeetingSnapshot(title=title, starts_at=starts_at)
        db.add(row)
    row.organizer, row.attendees, row.channel = organizer, attendees, channel
    db.commit()
    return row


if __name__ == "__main__":
    init_db()
    print(f"Database ready: {engine.url.render_as_string(hide_password=True)}")


# ------------------------------------------------------------------
# OAuth app credentials entered in the UI (fallback when env vars are not set)
# ------------------------------------------------------------------
def get_oauth_client(db, provider):
    row = db.query(AppSetting).filter_by(key="oauth_clients").one_or_none()
    try:
        data = json.loads(row.value) if row else {}
    except ValueError:
        data = {}
    c = data.get(provider) or {}
    try:
        return (c.get("client_id", ""), _dec(c.get("client_secret", "")))
    except Exception:
        return (c.get("client_id", ""), "")


def save_oauth_client(db, provider, client_id, client_secret):
    row = db.query(AppSetting).filter_by(key="oauth_clients").one_or_none()
    try:
        data = json.loads(row.value) if row else {}
    except ValueError:
        data = {}
    data[provider] = {"client_id": client_id.strip(), "client_secret": _enc(client_secret.strip())}
    if row:
        row.value = json.dumps(data)
    else:
        db.add(AppSetting(key="oauth_clients", value=json.dumps(data)))
    db.commit()


# ------------------------------------------------------------------
# User-defined targets: a variable, a target value and how often it applies
# ------------------------------------------------------------------
TARGET_FREQUENCIES = ["daily", "weekly", "biweekly", "monthly", "quarterly"]
TARGET_SETTING_KEY = "targets"


def targets_schema():
    """Suggested variables per platform (the UI also allows a custom name)."""
    return {"frequencies": TARGET_FREQUENCIES,
            "metrics": {p: [{"key": f, "label": l.replace("Min ", "").replace("Max ", "")}
                            for _k, l, f, _o, _d in rules] for p, rules in CRITERIA_RULES.items()}}


def get_targets(db):
    row = db.query(AppSetting).filter_by(key=TARGET_SETTING_KEY).one_or_none()
    try:
        data = json.loads(row.value) if row else []
    except ValueError:
        data = []
    return data if isinstance(data, list) else []


def save_targets(db, items):
    if not isinstance(items, list):
        raise ValueError("targets must be a list")
    if len(items) > 200:
        raise ValueError("Too many targets (max 200)")
    clean = []
    for i, t in enumerate(items):
        if not isinstance(t, dict):
            raise ValueError("Invalid target")
        platform = str(t.get("platform") or "").strip().lower()
        if platform not in CRITERIA_RULES and platform != "custom":
            raise ValueError(f"Unknown platform: {platform!r}")
        name = str(t.get("variable") or "").strip()[:80]
        if not name:
            raise ValueError("Each target needs a variable name")
        freq = str(t.get("frequency") or "").strip().lower()
        if freq not in TARGET_FREQUENCIES:
            raise ValueError("Frequency must be one of: " + ", ".join(TARGET_FREQUENCIES))
        try:
            value = float(t.get("target"))
        except (TypeError, ValueError):
            raise ValueError(f"Target value for '{name}' must be a number")
        direction = "max" if str(t.get("direction")).lower() == "max" else "min"
        clean.append({"id": str(t.get("id") or f"t{int(datetime.utcnow().timestamp()*1000)}{i}"),
                      "platform": platform, "variable": name, "target": value,
                      "frequency": freq, "direction": direction})
    row = db.query(AppSetting).filter_by(key=TARGET_SETTING_KEY).one_or_none()
    if row:
        row.value = json.dumps(clean)
    else:
        db.add(AppSetting(key=TARGET_SETTING_KEY, value=json.dumps(clean)))
    db.commit()
    return clean
