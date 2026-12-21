"""Parse the treatment module's text plan into structured fields, and produce the patient-safe view.
The plan text always follows the generator's fixed template (Problem / Goal / Objective N / Intervention N-M /
Monitoring / Safety / ### WEEKLY SESSION TIMELINE / ### EVIDENCE REFERENCES). If anything does not parse the
raw text is still kept and shown to the clinician."""
import re

_CODE = re.compile(r"\s*\((?:F\d{2}(?:\.\d+)?)\)\s*")
_QUESTIONNAIRE = re.compile(r"\b(?:PHQ-?9|GAD-?7|BDI(?:-II)?|CORE-?10|HAM-?D|MADRS)\b", re.I)
_SCORE_PAREN = re.compile(r"\s*\((?:[^()]*\b(?:PHQ|GAD|BDI|CORE)[^()]*)\)", re.I)
_CITE = re.compile(r"\s*\[G\d+(?:\s*[,;]\s*G?\d+)*\]")


def _section(text: str, start: str, ends: list[str]) -> str:
    m = re.search(start, text, re.S | re.I)
    if not m:
        return ""
    rest = text[m.end():]
    cut = len(rest)
    for e in ends:
        n = re.search(e, rest, re.S | re.I)
        if n:
            cut = min(cut, n.start())
    return rest[:cut].strip()


def parse(raw: str) -> dict:
    text = raw or ""
    body = re.sub(r"</?treatment_plan>", "", text)
    header = {}
    for key in ("Client Name", "DOB", "Age", "Date", "Diagnosis"):
        m = re.search(rf"^{key}:\s*(.+)$", body, re.M)
        if m:
            header[key.lower().replace(" ", "_")] = m.group(1).strip()

    ends_common = [r"\n\s*Objectives & Interventions:", r"\n\s*Objective \d+:", r"\n\s*Monitoring and Reassessment:", r"\n\s*Safety(?:,\s*Privacy,)?\s+and\s+Escalation", r"\n###", r"\n</?evidence_references>"]
    problem = _section(body, r"(?:Problem 1|Clinical Formulation & Pathway):", [r"\n\s*Goal:"] + ends_common)
    goal = _section(body, r"\n\s*Goal:", ends_common)
    gaps = _section(body, r"Clinical Information Gaps:", [r"\n\s*(?:Problem 1|Clinical Formulation & Pathway):"] + ends_common)
    monitoring = _section(body, r"Monitoring and Reassessment:", [r"\n\s*Safety(?:,\s*Privacy,)?\s+and\s+Escalation", r"\n###"])
    safety = _section(body, r"Safety(?:,\s*Privacy,)?\s+and\s+Escalation Considerations:", [r"\n###", r"\n</?evidence_references>"])
    references = _section(body, r"(?:### EVIDENCE REFERENCES|<evidence_references>)", [r"</evidence_references>", r"\Z"])

    objectives = []
    for om in re.finditer(r"Objective (\d+):\s*(.+?)(?=\n\s*Objective \d+:|\n\s*Monitoring and Reassessment:|\n###|\Z)", body, re.S):
        block = om.group(2)
        title = block.split("\n", 1)[0].strip()
        interventions = [i.strip() for i in re.findall(r"Intervention \d+-\d+:\s*(.+)", block)]
        objectives.append({"n": int(om.group(1)), "title": title, "interventions": interventions})

    weeks = []
    grouped_phases = []
    week_pat = re.compile(
        r"^\s*(?:[-*\u2022]\s*)?\**\s*(?:Weeks?|Sessions?)\s+(\d+)(?:\s*[-\u2013\u2014]\s*(\d+))?"
        r"(?:\s*\(\s*Session\s+(\d+)\s*\))?\s*\**\s*:?\s*\**\s*(.+?)\s*$",
        re.M | re.I,
    )
    for wm in week_pat.finditer(body):
        w_start = int(wm.group(1))
        w_end = int(wm.group(2)) if wm.group(2) else w_start
        s_num = int(wm.group(3)) if wm.group(3) else None
        line = re.sub(r"^\s*\[Focus\]\s*", "", wm.group(4).replace("**", ""), flags=re.I)
        hm = re.search(r"Homework\s*:\s*(.*?)(?:\s*Evidence\s*:.*)?$", line, re.I)
        homework = hm.group(1).strip().rstrip(".") if hm else ""
        main = re.split(r"\s*Homework\s*:", line, flags=re.I)[0].strip()
        main = re.split(r"\s*Evidence\s*:", main, flags=re.I)[0].strip()
        parts = re.split(r"\s+[-\u2013\u2014]\s+", main, maxsplit=1)
        focus, summary = parts[0].strip().strip("*").strip(), (parts[1].strip().rstrip(".") if len(parts) > 1 else "")
        label = f"Sessions {w_start}–{w_end}" if w_end > w_start else f"Session {w_start}"
        grouped_phases.append({"label": label, "start": w_start, "end": w_end, "focus": focus, "summary": summary})
        for w in range(w_start, w_end + 1):
            weeks.append({"week": w, "session": s_num if (s_num and w == w_start) else w,
                          "focus": focus, "summary": summary, "homework": homework})
    next_steps = []
    ns_section = _section(
        body,
        r"###\s*(?:NEXT[-\s]*STEPS(?:\s*(?:&|AND)\s*REVIEW)?\s*PLAN|SESSION\s+TIMELINE\s+OR\s+NEXT[-\s]*STEPS\s*PLAN)",
        [r"\n###", r"\n</?evidence_references>", r"\Z"],
    )
    if ns_section and not weeks:
        for raw_line in ns_section.splitlines():
            line = re.sub(r"^\s*(?:[-*\u2022]|\d+[.)])\s*", "", raw_line).strip()
            line = line.replace("**", "").strip()
            if not line:
                continue
            colon_idx = line.find(":")
            if 0 < colon_idx <= 60:
                next_steps.append({"phase": line[:colon_idx].strip(), "text": line[colon_idx + 1:].strip()})
            else:
                next_steps.append({"phase": "", "text": line})
    return {"header": header, "gaps": gaps, "problem": problem, "goal": goal, "objectives": objectives,
            "weeks": weeks, "grouped_phases": grouped_phases, "next_steps": next_steps, "monitoring": monitoring, "safety": safety, "references": references}


def has_plan_content(parsed: dict) -> bool:
    """True when a parsed plan has either a weekly session timeline or a next-steps review plan."""
    return bool(parsed.get("weeks") or parsed.get("next_steps"))


_RATIONALE = re.compile(r"\s*\(\s*Rationale:[^)]*\)", re.I)
_NOTE = re.compile(r"\s*\*+\s*Note:.*$", re.I | re.S)
_LABEL_CODE = re.compile(r"\s*\((?:[A-Z]{2,}(?:_[A-Z]+)+)\)")


def patient_text(value: str) -> str:
    """Remove diagnosis codes, questionnaire names/scores, citation tags and clinician-only notes from text shown to patients."""
    if not value:
        return value
    value = _NOTE.sub("", _RATIONALE.sub("", value)).replace("**", "").strip().strip("*").strip()
    v = _LABEL_CODE.sub("", _CODE.sub(" ", value))
    v = _SCORE_PAREN.sub("", v)
    v = re.sub(r"\b(?:PHQ-?9|GAD-?7|BDI(?:-II)?|CORE-?10)\s*(?:score\s*)?(?:from\s*\d+\s*to\s*[<>]?\s*\d+)?", "your check-in", v, flags=re.I)
    v = re.sub(r"\byour check-in\s+(?:\(\s*\)\s*)?", "your check-ins ", v)
    v = _CITE.sub("", v)
    v = re.sub(r"\(\s*e\.g\.,?\s*your check-ins?\s*\)", "", v)
    return re.sub(r"\s{2,}", " ", v).strip()


def patient_view(plan: dict) -> dict:
    return {
        "goal": patient_text(plan["goal"]),
        "problem": patient_text(plan["problem"]),
        "objectives": [{"n": o["n"], "title": patient_text(o["title"]),
                        "interventions": [patient_text(i) for i in o["interventions"]]} for o in plan["objectives"]],
        "weeks": [{**w, "focus": patient_text(w["focus"]), "summary": patient_text(w["summary"]),
                   "homework": patient_text(w["homework"])} for w in plan["weeks"]],
        "grouped_phases": [{**g, "focus": patient_text(g["focus"]), "summary": patient_text(g["summary"])}
                           for g in plan.get("grouped_phases", [])],
        "next_steps": [{"phase": patient_text(s["phase"]), "text": patient_text(s["text"])} for s in plan.get("next_steps", [])],
        "monitoring": patient_text(plan["monitoring"]),
        "safety": patient_text(plan["safety"]),
        "gaps": patient_text(plan["gaps"]),
        "references": "",
    }
