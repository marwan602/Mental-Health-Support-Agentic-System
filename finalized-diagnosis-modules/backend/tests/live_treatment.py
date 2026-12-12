"""Live check of module 2 (treatment plan): real NICE retrieval + the real Gemma model. Run: ../.venv/bin/python tests/live_treatment.py"""
import sys, time
sys.path.insert(0, ".")
from app import config, plan_text
from app.adapters import treatment as TR
from app.ports import EngineError
from tests.test_real_modules import record

rec = record()
ad = TR.EngineTreatment()
t0 = time.time()
for attempt in range(1, 11):
    try:
        res = ad.generate(rec)
        break
    except EngineError as e:
        print(f"attempt {attempt}: {e.code} retryable={e.retryable} - {e.message[:160]}")
        if not e.retryable or attempt == 10:
            raise
        time.sleep(20)
print(f"generated in {time.time()-t0:.0f}s, {len(res.raw_text)} chars, mode={res.mode}")
parsed = plan_text.parse(res.raw_text)
print("objectives:", len(parsed["objectives"]), "| weeks:", len(parsed["weeks"]), "| goal:", parsed["goal"][:100])
print("first week:", parsed["weeks"][0] if parsed["weeks"] else None)
patient = plan_text.patient_view(parsed)
import re
leak = re.findall(r"F\d\d|PHQ|GAD|CORE-10|\[G\d", str(patient))
print("leaks in patient view:", leak)
open("/tmp/live_plan.txt", "w").write(res.raw_text)
