"""Recognize clear participation controls at the start of a patient reply."""
import re

_PREFIX = r"(?:please |(?:can|could) we |let's |i (?:want|need|would like) to )?"
_STOP = re.compile(
    _PREFIX + r"(?:stop|end)(?: (?:the|this) (?:whole )?(?:assessment|interview|conversation))?"
    r"(?: (?:here|now|for today))?(?:,? please)?[.!?]?(?=$|[.!?]\s|(?<=[.!?])\s)", re.I)
_PAUSE = re.compile(
    _PREFIX + r"(?:pause|take a break)(?: (?:the|this) (?:whole )?(?:assessment|interview|conversation))?"
    r"(?: (?:here|now|for now|for today))?(?:,? please)?[.!?]?(?=$|[.!?]\s|(?<=[.!?])\s)", re.I)
_SKIP_CHECK_IN = re.compile(
    r"\b(?:can we|could we|let's|please) skip (?:the |this |today's )?"
    r"(?:check-in|assessment)(?: (?:today|for now|for today))?(?: and just chat)?[.!?]?$", re.I)
_SKIP = re.compile(
    _PREFIX + r"skip(?: (?:just )?(?:it|that|this|(?:that|this|the) (?:question|topic)))?"
    r"(?: and (?:continue|move on)\b[^.!?]*)?(?:,? please)?[.!?]?", re.I)


_DETAIL_BOUNDARY = re.compile(
    r"(?:^|(?<=[.!?])\s+|(?<=[,;])\s+)i (?:really )?(?:don't|do not) want to "
    r"(?:go into (?:more )?details?|talk about (?:it|this)(?: any more)?)"
    r" (?:right now|at the moment)[.!?]?$", re.I)


def participation_action(text):
    text = text.strip().replace("’", "'")
    if _STOP.match(text):
        return "stop"
    if _PAUSE.match(text) or _SKIP_CHECK_IN.search(text) or _DETAIL_BOUNDARY.search(text):
        return "pause"
    if _SKIP.fullmatch(text):
        return "skip"
    return None
