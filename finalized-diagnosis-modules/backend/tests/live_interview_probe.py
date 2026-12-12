"""Replay a saved patient's replies through the LIVE interviewer and report wording metrics.
Run: ../.venv/bin/python -u tests/live_interview_probe.py [assessment-id-prefix]   (reads data/hawen.sqlite3, prints questions)"""
import re, sqlite3, sys, time
sys.path.insert(0, ".")
from app import config
from app.adapters.assessment import EngineAssessment
from app.ports import EngineError

db = sqlite3.connect(str(config.ROOT / "data" / "hawen.sqlite3")); db.row_factory = sqlite3.Row
prefix = sys.argv[1] if len(sys.argv) > 1 else ""
a = db.execute("select id from assessments where state='complete' and id like ? order by created_at desc limit 1", (prefix + "%",)).fetchone()
replies = [r["text"] for r in db.execute("select text from assessment_messages where assessment_id=? and speaker='patient' order by seq", (a["id"],))]
print(f"replaying {len(replies)} saved replies from assessment {a['id'][:8]}", flush=True)


def patient_retry(call):
    for attempt in range(40):
        try:
            return call()
        except EngineError as e:
            print(f"   ({e.code} retryable={e.retryable}; waiting)", flush=True)
            if not e.retryable:
                raise
            time.sleep(15)


ad = EngineAssessment("live")
ref, turn = ad.start("Yasmin", 22)
qs = [turn.text]
for i, text in enumerate(replies, 1):
    if turn.state == "complete":
        break
    print(f"\nYOU {i}: {text}")
    turn = patient_retry(lambda: ad.reply(ref, turn.engine_question_ref, text))
    qs.append(turn.text)
    print(f"AI  {i}: {turn.text}", flush=True)
if turn.state != "complete":
    turn = patient_retry(lambda: ad.stop(ref, turn.engine_question_ref)); qs.append(turn.text)
questions = qs[1:-1]
stock = sum(1 for q in qs[1:] if re.match(r"(?i)\s*(it sounds|it seems|that sounds)", q))
print("\n==== METRICS ====")
print(f"interviewer turns: {len(qs)-1}  | start with 'It sounds/It seems/That sounds': {stock}")
firsts = [" ".join(re.sub(r"[^\w' ]", " ", q.lower()).split()[:2]) for q in qs[1:-1]]
print("openings:", firsts)
print("repeated two-word openings:", [f for f in set(firsts) if firsts.count(f) > 1])
print("asked when it began after 'yesterday':", [q for q in qs[1:] if re.search(r"when did .*(start|begin|first notice)", q, re.I)])
print("feeling words the patient never used:", [w for q in qs[1:] for w in re.findall(r"overwhelm\w*|heavy|heavier|devastat\w*|weighed", q, re.I)])
print("\nCLOSING:", qs[-1])
