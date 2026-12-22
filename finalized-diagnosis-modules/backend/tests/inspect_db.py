"""Read-only tour of the hawen database. It never writes and never prints password hashes or session tokens.

  ../.venv/bin/python tests/inspect_db.py                     overview: every table, row count, columns
  ../.venv/bin/python tests/inspect_db.py --check             integrity report (broken links, impossible states); exit code 1 if any problem
  ../.venv/bin/python tests/inspect_db.py --patient EMAIL     one person's whole journey, in order
  ../.venv/bin/python tests/inspect_db.py --table assessment_messages [--limit 20]   rows of one table
  ../.venv/bin/python tests/inspect_db.py --db /path/to/hawen.sqlite3    another database file (default: data/hawen.sqlite3)
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

HIDDEN = {"password_hash", "token_hash"}
FOREIGN_KEY_CHECKS = {   # (description, SQL that must return no rows)
    "every patient-owned row points at an existing user": " UNION ALL ".join(
        f"SELECT '{t}' AS t, patient_id FROM {t} WHERE patient_id NOT IN (SELECT id FROM users)"
        for t in ("assessments", "plans", "therapy_sessions", "practices", "checkins", "safety_flags", "journal_entries", "activity_logs", "talk_messages",
                  "session_feedback", "therapy_state", "user_prefs", "trusted_contacts", "progress_reviews")),
    "every assessment message and reply belongs to an assessment": "SELECT 'm', id FROM assessment_messages WHERE assessment_id NOT IN (SELECT id FROM assessments) "
                                                                    "UNION ALL SELECT 'r', id FROM assessment_replies WHERE assessment_id NOT IN (SELECT id FROM assessments)",
    "every therapy message belongs to a therapy session": "SELECT id FROM therapy_messages WHERE session_id NOT IN (SELECT id FROM therapy_sessions)",
    "every plan comes from an existing assessment": "SELECT id FROM plans WHERE assessment_id NOT IN (SELECT id FROM assessments)",
    "every therapy session uses an existing plan": "SELECT id FROM therapy_sessions WHERE plan_id NOT IN (SELECT id FROM plans)",
    "every login session belongs to a user": "SELECT user_id FROM auth_sessions WHERE user_id NOT IN (SELECT id FROM users)",
}
RULE_CHECKS = {
    "emails are unique (ignoring case)": "SELECT lower(email) FROM users GROUP BY lower(email) HAVING count(*)>1",
    "passwords are stored hashed, never as plain text": "SELECT id FROM users WHERE password_hash NOT LIKE 'scrypt$%' AND password_hash NOT LIKE '%$%'",
    "a patient has at most one open assessment": "SELECT patient_id FROM assessments WHERE state NOT IN ('complete','failed') GROUP BY patient_id HAVING count(*)>1",
    "a patient has at most one open therapy session": "SELECT patient_id FROM therapy_sessions WHERE state NOT IN ('complete','failed') GROUP BY patient_id HAVING count(*)>1",
    "assessment message numbers run 1,2,3 with no gaps": "SELECT assessment_id FROM assessment_messages GROUP BY assessment_id HAVING max(seq)<>count(*) OR min(seq)<>1",
    "therapy message numbers run 1,2,3 with no gaps": "SELECT session_id FROM therapy_messages GROUP BY session_id HAVING max(seq)<>count(*) OR min(seq)<>1",
    "a completed assessment has a handoff and a completion time": "SELECT id FROM assessments WHERE state='complete' AND (handoff_json IS NULL OR completed_at IS NULL)",
    "accepted_replies equals the saved patient messages": "SELECT a.id FROM assessments a WHERE a.accepted_replies <> (SELECT count(*) FROM assessment_messages m WHERE m.assessment_id=a.id AND m.speaker='patient' AND m.kind <> 'clinician_chat')",
    "a completed therapy session has a summary and a completion time": "SELECT id FROM therapy_sessions WHERE state='complete' AND (summary_json IS NULL OR completed_at IS NULL)",
    "therapy session numbers are unique per patient": "SELECT patient_id FROM therapy_sessions GROUP BY patient_id, number HAVING count(*)>1",
    "check-in levels are within 0 to 100": "SELECT id FROM checkins WHERE level NOT BETWEEN 0 AND 100",
    "feedback ratings are within 1 to 5": "SELECT session_id FROM session_feedback WHERE rating NOT BETWEEN 1 AND 5",
    "a plan decision is pending, approved or revised": "SELECT id FROM plans WHERE decision NOT IN ('pending','approved','revised')",
    "stored JSON columns are valid JSON": "SELECT 'handoff', id FROM assessments WHERE handoff_json IS NOT NULL AND json_valid(handoff_json)=0 "
                                          "UNION ALL SELECT 'summary', id FROM therapy_sessions WHERE summary_json IS NOT NULL AND json_valid(summary_json)=0 "
                                          "UNION ALL SELECT 'therapy_state', patient_id FROM therapy_state WHERE json_valid(state_json)=0",
    "every patient who has a plan or assessment has a clinician assigned": "SELECT DISTINCT patient_id FROM assessments WHERE patient_id NOT IN (SELECT patient_id FROM assignments)",
}


def connect(path):
    if not Path(path).exists():
        sys.exit(f"No database at {path}. Start the app once (./run.sh) or pass --db.")
    c = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def tables(c):
    return [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def check(c):
    """Returns a list of (rule, offending rows). Empty list = healthy."""
    problems = []
    if c.execute("PRAGMA foreign_key_check").fetchall():
        problems.append(("SQLite's own foreign-key check", [tuple(r) for r in c.execute("PRAGMA foreign_key_check")]))
    for name, sql in {**FOREIGN_KEY_CHECKS, **RULE_CHECKS}.items():
        rows = [tuple(r) for r in c.execute(sql).fetchall()]
        if rows:
            problems.append((name, rows))
    return problems


def overview(c):
    print(f"{'table':22} {'rows':>6}  columns")
    for t in tables(c):
        n = c.execute(f"SELECT count(*) FROM {t}").fetchone()[0]
        cols = [r["name"] for r in c.execute(f"PRAGMA table_info({t})")]
        print(f"{t:22} {n:>6}  {', '.join(cols)}")
    print("\nusers by role:", {r[0]: r[1] for r in c.execute("SELECT role, count(*) FROM users GROUP BY role")})
    print("assessments by state:", {r[0]: r[1] for r in c.execute("SELECT state, count(*) FROM assessments GROUP BY state")})
    print("plans by decision:", {f'{r[0]}/{r[1]}': r[2] for r in c.execute("SELECT status, decision, count(*) FROM plans GROUP BY 1,2")})
    print("therapy sessions by state:", {r[0]: r[1] for r in c.execute("SELECT state, count(*) FROM therapy_sessions GROUP BY state")})
    print("jobs by status:", {r[0]: r[1] for r in c.execute("SELECT status, count(*) FROM jobs GROUP BY status")})


def rows(c, table, limit):
    if table not in tables(c):
        sys.exit(f"Unknown table {table}. Tables: {', '.join(tables(c))}")
    for r in c.execute(f"SELECT * FROM {table} ORDER BY rowid DESC LIMIT ?", (limit,)):
        d = {k: ("<hidden>" if k in HIDDEN else (v[:120] + "..." if isinstance(v, str) and len(v) > 120 else v)) for k, v in dict(r).items()}
        print(json.dumps(d, ensure_ascii=False))


def patient(c, email):
    u = c.execute("SELECT id,name,email,role,age,created_at FROM users WHERE lower(email)=lower(?)", (email,)).fetchone()
    if not u:
        sys.exit(f"No user with email {email}")
    print(f"USER {u['name']} <{u['email']}> role={u['role']} age={u['age']} created {u['created_at']}")
    print(f"  login sessions open: {c.execute('SELECT count(*) FROM auth_sessions WHERE user_id=?', (u['id'],)).fetchone()[0]}")
    for a in c.execute("SELECT * FROM assessments WHERE patient_id=? ORDER BY created_at", (u["id"],)):
        print(f"\nASSESSMENT {a['id'][:8]} state={a['state']} mode={a['engine_mode']} answers={a['accepted_replies']} started {a['created_at']}")
        for m in c.execute("SELECT seq,speaker,text FROM assessment_messages WHERE assessment_id=? ORDER BY seq", (a["id"],)):
            print(f"  {m['seq']:>2} {m['speaker']:<11} {m['text'][:110]}")
    for p in c.execute("SELECT * FROM plans WHERE patient_id=? ORDER BY created_at", (u["id"],)):
        print(f"\nPLAN {p['id'][:8]} status={p['status']} decision={p['decision']} from assessment {p['assessment_id'][:8]} ({len(p['raw_text'] or '')} characters of text)")
    for s in c.execute("SELECT * FROM therapy_sessions WHERE patient_id=? ORDER BY number", (u["id"],)):
        n = c.execute("SELECT count(*) FROM therapy_messages WHERE session_id=?", (s["id"],)).fetchone()[0]
        print(f"\nTHERAPY SESSION {s['number']} ({s['id'][:8]}) state={s['state']} phase={s['phase']} messages={n} plan {s['plan_id'][:8]}")
    for label, sql in (("practices", "SELECT count(*), sum(done) FROM practices WHERE patient_id=?"), ("check-ins", "SELECT count(*), 0 FROM checkins WHERE patient_id=?"),
                       ("journal entries", "SELECT count(*), 0 FROM journal_entries WHERE patient_id=?"), ("safety flags", "SELECT count(*), 0 FROM safety_flags WHERE patient_id=?")):
        n, done = c.execute(sql, (u["id"],)).fetchone()
        print(f"{label}: {n}" + (f" ({done or 0} done)" if label == "practices" else ""))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(Path(__file__).resolve().parents[2] / "data" / "hawen.sqlite3"))
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--patient")
    ap.add_argument("--table")
    ap.add_argument("--limit", type=int, default=20)
    a = ap.parse_args()
    c = connect(a.db)
    if a.check:
        problems = check(c)
        for name in list(FOREIGN_KEY_CHECKS) + list(RULE_CHECKS):
            bad = next((r for n, r in problems if n == name), None)
            print(("FAIL " if bad else "ok   ") + name + (f"  -> {bad[:3]}" if bad else ""))
        print("\nHEALTHY" if not problems else f"\n{len(problems)} PROBLEM(S)")
        sys.exit(1 if problems else 0)
    if a.patient:
        return patient(c, a.patient)
    if a.table:
        return rows(c, a.table, a.limit)
    overview(c)


if __name__ == "__main__":
    main()
