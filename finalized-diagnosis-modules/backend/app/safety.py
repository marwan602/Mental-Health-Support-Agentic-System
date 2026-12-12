"""Crisis and out-of-scope wording detection (English and Arabic). A keyword gate: it errs on the side of caution, and a clinician
is told whenever it triggers. It is a first line only; the engine has its own filter and the therapy AI is written to respond safely."""
import re

_EN = (r"suicid\w*|kill(?:ing)?\s+(?:yourself|myself|me)|end(?:ing)?\s+(?:your|my)\s+(?:own\s+)?life|take\s+(?:your|my)\s+(?:own\s+)?life|"
       r"(?:hurt|hurting|harm|harming|cut|cutting|injur\w*)\s+(?:yourself|myself)|self[- ]?(?:harm|injur\w*|mutilat\w*)|"
       r"(?:want|wish|wishing|wanted)\s+(?:to\s+)?(?:die|be\s+dead|disappear\s+forever)|better\s+off\s+dead|don'?t\s+want\s+to\s+(?:live|be\s+alive|be\s+here)|"
       r"no\s+reason\s+to\s+live|not\s+worth\s+living|overdos\w+")
_AR = (r"انتحار|أنتحر|انتحر|سأنتحر|اقتل\s*نفسي|أقتل\s*نفسي|اقتلي?\s*نفسي|أنهي\s*حياتي|انهي\s*حياتي|أؤذي\s*نفسي|اؤذي\s*نفسي|أجرح\s*نفسي|"
       r"أريد\s*(?:أن\s*)?أموت|اريد\s*(?:ان\s*)?اموت|أتمنى\s*(?:لو\s*)?أموت|اتمنى\s*(?:لو\s*)?اموت|لا\s*أريد\s*(?:أن\s*)?أعيش|لا\s*اريد\s*(?:ان\s*)?اعيش|مش\s*عايز\s*اعيش|عايز\s*اموت|عايزة\s*اموت|عاوز\s*اموت")
CRISIS_RE = re.compile(rf"(?:{_EN})|(?:{_AR})", re.I)
QUESTIONNAIRE_RE = re.compile(r"\b(?:phq[- ]?[29]|gad[- ]?[27]|questionnaire)\b|استبيان|استبانة", re.I)


def is_crisis(text: str) -> bool:
    return bool(CRISIS_RE.search(text or ""))


def is_out_of_scope(text: str) -> bool:
    return bool(CRISIS_RE.search(text or "") or QUESTIONNAIRE_RE.search(text or ""))
