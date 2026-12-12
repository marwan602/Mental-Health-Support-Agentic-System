"""Treatment-plan adapters. live = integration.treatment_runner.generate_treatment_plan (NICE guideline RAG + Gemma,
judge disabled: the audit judge was an experiment and is not part of the system). fixture = a template plan built from
the assessment handoff, standing in for the whole module while no provider key is present."""
import re

from .. import config
from ..ports import EngineError, PlanResult

_WEEKS = [
    ("Assessment & Psychoeducation", "Establish rapport, review the assessment, and discuss the nature and course of low mood", "Begin daily mood monitoring and a sleep log"),
    ("Psychoeducation & Behavioral Activation", "Review the logs and introduce the link between activity and mood", "Plan a structured activity schedule with 2-3 small activities"),
    ("Behavioral Activation & Sleep Hygiene", "Review the activity schedule and introduce sleep hygiene principles", "Keep the schedule and try 2-3 sleep habits"),
    ("Behavioral Activation & Cognitive Assessment", "Address barriers to activity and begin noticing unhelpful automatic thoughts", "Start a thought record for one situation a day"),
    ("Cognitive Restructuring", "Review thought records and introduce balanced alternative thoughts", "Continue the thought record and challenge one negative thought"),
    ("Cognitive Restructuring & Problem Solving", "Continue cognitive work and introduce a step-by-step problem-solving method", "Apply problem solving to one current difficulty"),
    ("Cognitive Restructuring & Functional Re-engagement", "Apply skills to real situations and plan gradual re-engagement with work or valued activities", "Take one small step toward re-engagement"),
    ("Mid-Treatment Review & Consolidation", "Review progress toward goals together and consolidate skills", "Keep applying skills and note what is helping"),
    ("Skill Refinement & Relapse Prevention Introduction", "Refine skills and begin naming personal triggers and early warning signs", "List your personal triggers and early warning signs"),
    ("Relapse Prevention Planning", "Build a personalised relapse prevention plan with coping strategies and supports", "Draft your relapse prevention plan"),
    ("Coping Consolidation", "Practise coping strategies and review the relapse prevention plan", "Rehearse one coping strategy each day"),
    ("Termination & Relapse Prevention", "Review progress, celebrate change and agree the maintenance plan", "Follow your final maintenance plan"),
]


def _fixture_plan(record: dict) -> str:
    demo = record["demographics"]
    handoff = record.get("assessment_handoff") or {}
    quotes = [e["quote"] for e in handoff.get("evidence", [])][:3]
    concerns = " · ".join(f"“{q.rstrip('.')}”" for q in quotes) or "low mood and reduced functioning"
    lines = [
        f"Client Name: {demo['name']}", f"DOB: {demo.get('dob') or 'N/A'}", f"Age: {demo['age']}",
        "Date: today", "Diagnosis: (F32.1) Major Depressive Disorder, Single Episode, Moderate (provisional)", "",
        "Clinical Information Gaps: Earlier similar episodes and current medication are not documented.", "",
        f"Problem 1: Depressive symptoms affecting mood, energy, sleep and daily routine. In the patient's words: {concerns}", "",
        "Goal: Re-engage in a steady daily routine, improve sleep, and reduce depressive symptoms (PHQ-9 score from baseline toward the mild range) within 12 weeks.", "",
        "Objective 1: Build a collaborative understanding of low mood and agree treatment goals.",
        "    Intervention 1-1: Collaboratively define goals and share the cognitive model of depression [G1].",
        "    Intervention 1-2: Monitor mood and sleep daily to find patterns [G1].", "",
        "Objective 2: Increase engagement in meaningful activities through behavioral activation.",
        "    Intervention 2-1: Identify activities that previously brought pleasure or accomplishment [G2].",
        "    Intervention 2-2: Build a graded activity schedule starting with small steps and review mood changes [G2].", "",
        "Objective 3: Identify and challenge unhelpful automatic thoughts.",
        "    Intervention 3-1: Teach the patient to notice automatic thoughts linked to low mood [G2].",
        "    Intervention 3-2: Use thought records to build balanced alternatives [G3].", "",
        "Objective 4: Improve sleep through behavioral strategies.",
        "    Intervention 4-1: Teach sleep hygiene and a steady wake-up time [G3].",
        "    Intervention 4-2: Review sleep patterns and adjust strategies weekly [G3].", "",
        "Objective 5: Prepare for the end of treatment and prevent relapse.",
        "    Intervention 5-1: Name triggers and early warning signs [G3].",
        "    Intervention 5-2: Write a relapse prevention and maintenance plan [G3].", "",
        "Monitoring and Reassessment: Review mood, sleep and functioning weekly with a standard check-in (CORE-10); reassess the plan every four weeks [G1].", "",
        "Safety and Escalation Considerations: Continue to ask about safety. If thoughts of self-harm or suicide are raised, a clinician must complete an urgent risk assessment and crisis escalation; therapy does not replace emergency care.", "",
        "### WEEKLY SESSION TIMELINE",
    ]
    for i, (focus, summary, hw) in enumerate(_WEEKS, 1):
        lines.append(f"- Week {i} (Session {i}): {focus} - {summary}. Homework: {hw}. Evidence: [G{1 + i // 5}].")
    lines += ["", "### EVIDENCE REFERENCES", "[G1] NICE guideline, recommendations on psychological interventions for depression.",
              "[G2] NICE guideline, behavioural activation and cognitive behavioural therapy.", "[G3] NICE guideline, relapse prevention and review."]
    return "\n".join(lines)


class FixtureTreatment:
    mode = "fixture"

    def generate(self, record: dict) -> PlanResult:
        from .. import faults
        faults.hit("treatment")
        return PlanResult(raw_text=_fixture_plan(record), mode="fixture")


class EngineTreatment:
    mode = "live"

    def __init__(self):
        config.engine_paths()
        missing = config.missing_keys("treatment", "live")
        if missing:
            raise EngineError("MISSING_KEYS", "Missing API key(s): " + ", ".join(missing))

    def generate(self, record: dict) -> PlanResult:
        from integration.patient_record import build_treatment_input
        from integration.treatment_runner import generate_treatment_plan
        try:
            result = generate_treatment_plan(build_treatment_input(record), backend=config.TREATMENT_BACKEND, run_judge=False,
                                             generator_model=config.env_model("HAWEN_TREATMENT_MODEL"))
        except Exception as exc:  # noqa: BLE001
            text = str(exc)
            from .assessment import DAILY_MESSAGE, DAILY_QUOTA
            if DAILY_QUOTA.search(text):
                raise EngineError("PROVIDER_QUOTA_DAILY", DAILY_MESSAGE) from exc
            retry = bool(re.search(r"\b(?:429|500|502|503|504)\b|timed? ?out|unavailable|quota|rate[- ]?limit|RESOURCE_EXHAUSTED|overloaded|network error|read operation|connection (?:reset|aborted|refused|error)|ReadTimeout|ConnectError|RemoteProtocolError|DeadlineExceeded", text, re.I))
            raise EngineError("PROVIDER_UNAVAILABLE" if retry else "ENGINE_FAILED", f"{type(exc).__name__}: {text[:200]}", retryable=retry) from exc
        raw = (result.get("treatment_plan") or "").strip()
        if not raw:
            raise EngineError("ENGINE_FAILED", "The treatment module returned an empty plan.")
        return PlanResult(raw_text=raw, mode="live")


def build(mode: str):
    return FixtureTreatment() if mode == "fixture" else EngineTreatment()
