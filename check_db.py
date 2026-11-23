import sqlite3

conn = sqlite3.connect("team_pulse.db")
cur = conn.cursor()

# List tables
cur.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name;")
tables = [r[0] for r in cur.fetchall()]
print("Tables:", tables)
print()

# Count rows per table
for t in tables:
    cur.execute(f"SELECT COUNT(*) FROM {t};")
    print(f"  {t}: {cur.fetchone()[0]} rows")
print()

# Employee snapshot breakdown
cur.execute("""
    SELECT platform, COUNT(*), MIN(snapshot_date), MAX(snapshot_date)
    FROM employee_snapshots
    GROUP BY platform
""")
print("Employee snapshots by platform:")
for platform, count, first, last in cur.fetchall():
    print(f"  {platform:8}  rows={count:4}  {first} → {last}")

print()
cur.execute("SELECT title, starts_at, attendees FROM meeting_snapshots ORDER BY starts_at DESC LIMIT 10;")
meetings = cur.fetchall()
print(f"Meetings captured: {len(meetings)}")
for title, starts, attendees in meetings:
    print(f"  {starts}  ({attendees} attendees)  {title}")

conn.close()