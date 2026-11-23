# Team Pulse — Run Guide

Complete setup, migration expectations, and a 60-second smoke test for the
detailed-report storage + comparison + AI analysis workflow.

---

## 1. What changed vs the old version

| Area | Before | After |
|---|---|---|
| **Saving data** | Only "Snapshot Now" → writes 1 row/employee/platform/day to `employee_snapshots` | New **Save Report** button with **manual start + end dates**. Writes 55 detailed columns per employee per report into `report_employee_metrics`, plus the full raw API response into `platform_raw` |
| **ClickUp** | Separate tab only | Merged into the Save pipeline. Every saved report includes ClickUp tasks + chat per person |
| **Comparison** | None | New **Compare Reports** tab. Pick any two saved reports → per-employee A/B/Δ/% table across every metric. "Only in A / Only in B" flagged, excluded from delta math |
| **AI analysis** | Single-snapshot review | New `/api/reports/employee-analysis` sends **previous + current + server-computed delta** for all 4 platforms. New "Change Since Last Report" section |
| **AI key storage** | Browser `localStorage` only | Server-side `GEMINI_API_KEY` env preferred. Browser fallback if env missing (with warning) |
| **AI hallucinations** | Not checked | Server verifies every number in the AI response appears in the input. Rejects otherwise |
| **Mappings** | `localStorage` only | Stored in DB (`project_mappings`). Auto-migrates existing `localStorage.tpMappings` on first load |
| **`employee_snapshots`** | Only store | **UNTOUCHED**. Still exists. Still feeds Team Overview. New saves also upsert into it |

---

## 2. Files to replace

| File | What to do |
|---|---|
| `database.py` | Replace entirely with new version |
| `app.py` | Replace entirely with new version |
| `dashboard.html` | Replace entirely. Part 1 + Part 2 assembled (see below) |
| `RUN.md` | This file (new) |
| `deprecated_schemas.sql` | Auto-generated on first run (archives dropped tables) |
| `team_pulse.db` | **No manual action** — migration is automatic and non-destructive |

