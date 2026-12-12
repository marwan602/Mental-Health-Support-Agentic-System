"""Live check of module 3 (therapy): the real TherapySession with Nemotron + Gemma. Run: ../.venv/bin/python tests/live_therapy.py"""
import sys, time, json
sys.path.insert(0, ".")
from app.adapters import therapy as T
from app.ports import EngineError
from tests.test_real_modules import record

plan = open("/tmp/live_plan.txt").read()
rec = record(plan)
ad = T.EngineTherapy()


def patient_retry(call, what):
    for attempt in range(1, 13):
        try:
            return call()
        except EngineError as e:
            print(f"  [{what}] attempt {attempt}: {e.code} retryable={e.retryable} - {e.message[:140]}")
            if not e.retryable or attempt == 12:
                raise
            time.sleep(20)


t0 = time.time()
started = patient_retry(lambda: ad.start(rec, "", 1, None), "start")
print(f"started in {time.time()-t0:.0f}s")
print("GREETING:", started.greeting[:300])
print("AGENDA GOAL:", started.agenda["goal"])
for o in started.agenda["objectives"]:
    print("  -", o["phase"], "|", o["title"], "|", o["intervention"])
replies = ["I'm okay I guess. Pretty tired, work has been a lot.", "Yes, that sounds right. I keep putting things off and then feel guilty.",
           "Mostly I think I'm letting everyone down. My manager noticed I missed a shift.", "I could try writing the thought down, I guess.",
           "Okay, I'll try the thought record once this week."]
state = "awaiting_reply"
for i, text in enumerate(replies):
    if state == "complete":
        break
    t1 = time.time()
    turn = patient_retry(lambda: ad.reply(started.ref, text, []), f"turn {i+1}")
    state = turn.state
    print(f"TURN {i+1} ({time.time()-t1:.0f}s) phase={turn.phase} control={turn.session_control} intervention={turn.intervention}\n   PATIENT: {text}\n   GUIDE: {turn.text[:260]}")
done = patient_retry(lambda: ad.finish(started.ref, rec, [], 1), "finish")
print("STATE PATCH:", json.dumps(done.state_patch)[:600])
print("HOMEWORK:", done.homework, "| NEXT TOPICS:", done.next_topics, "| DELIVERED:", done.delivered, "| patch status:", done.archive.get("state_patch_status"))
