"""Therapist Model Monitoring Evaluator: embeds all 9 clinical rubric prompts in Python,
merges evaluations into 2 grouped calls per session (universal + modality) with single-scale
fallback retry, reverse-scores (R) items, normalizes scores in Python respecting
null/assessable/applicable/not_done/used flags, and supports both sequential generate_content
(default) and Gemini Batch API (USE_GEMINI_BATCH_API=true)."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from .monitoring_prompts import RUBRIC_PROMPTS, RUBRIC_SPECS

UNIVERSAL_SCALES = ("WAI", "TES", "HTAIS", "PCEPS", "RRO")
CBT_SCALES = ("CTRS", "CSPRS-CBT")
IPT_SCALES = ("IPT-AQS", "CSPRS-IPT")
MODALITY_SCALES = CBT_SCALES + IPT_SCALES
ALL_SCALES = UNIVERSAL_SCALES + MODALITY_SCALES

MAX_OUTPUT_TOKENS = 16384


def get_model_id() -> str:
    """Return configured monitoring model ID (default: verified Flash-Lite model)."""
    return (os.environ.get("MONITORING_MODEL_ID") or "gemini-3.5-flash-lite").strip()


MODEL_ID = get_model_id()


def use_gemini_batch_api() -> bool:
    """Batch API flag (defaults to false while restricted on this key tier)."""
    return os.environ.get("USE_GEMINI_BATCH_API", "false").strip().lower() in ("1", "true", "yes", "on")


def resolve_api_key() -> str | None:
    """Consistent API key resolution matching app.config priority."""
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")


def load_rubrics(_prompts_root: Path | None = None) -> dict[str, str]:
    """Return all 9 embedded clinical rubric prompts directly from Python (no filesystem reads)."""
    return dict(RUBRIC_PROMPTS)


def render_verbatim_prompt(template: str, transcript_text: str, intake_form: str = "") -> str:
    """Substitute {{diag}} and {{intake_form}} verbatim without wrapping in a competing prompt."""
    intake = (intake_form or "").strip() or "Not provided"
    return (
        template
        .replace("{{diag}}", transcript_text)
        .replace("{{intake_form}}", intake)
    )


def _strip_trailing_context(template: str) -> str:
    """Remove only the trailing shared context placeholder section(s) from a rubric prompt
    so [Client Background Information] and [Counseling Dialogue] can be placed once at the top."""
    text = template.strip()
    text = re.sub(
        r"\n*\s*\[Client Background Information\]:\s*\n\s*\{\{intake_form\}\}\s*",
        "\n",
        text,
        flags=re.I,
    )
    text = re.sub(
        r"\n*\s*(?:\[Counseling Dialogue\]|DIALOGUE):\s*\n\s*\{\{diag\}\}\s*$",
        "",
        text,
        flags=re.I,
    )
    return text.strip()


def build_grouped_prompt(
    scales: tuple[str, ...] | list[str],
    transcript_text: str,
    intake_form: str = "",
) -> str:
    """Build a single grouped prompt placing shared client background & dialogue ONCE at the top,
    followed by the complete original rules, scales, and item lists for every requested rubric."""
    intake = (intake_form or "").strip() or "Not provided"
    scale_list = [sc for sc in scales if sc in RUBRIC_PROMPTS]
    keys_json = ", ".join(f'"{sc}"' for sc in scale_list)

    sections: list[str] = [
        "[Client Background Information]:",
        intake,
        "",
        "[Counseling Dialogue]:",
        transcript_text,
        "",
        "====================================================================",
        "GROUPED EVALUATION OUTPUT INSTRUCTIONS",
        "====================================================================",
        f"Evaluate the counseling dialogue above on EVERY one of the following clinical scales: {keys_json}.",
        "Follow EVERY original rule, anchor scale, and item list for each scale below verbatim.",
        "Return ONE valid JSON object with these exact top-level keys: " + keys_json + ".",
        "Each top-level key's value MUST follow that scale's exact original JSON structure "
        '(e.g. {"items": [...]} and for "IPT-AQS" also "techniques": [...]).',
        "Do NOT omit any requested scale or any item within a scale. Output raw JSON only.",
    ]

    for sc in scale_list:
        body = _strip_trailing_context(RUBRIC_PROMPTS[sc])
        sections.extend(
            [
                "",
                "====================================================================",
                f"SCALE: {sc}",
                "====================================================================",
                body,
            ]
        )

    return "\n".join(sections)


def strip_json_fences(raw_text: str) -> str:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def parse_json_robust(raw_text: str) -> dict[str, Any]:
    cleaned = strip_json_fences(raw_text)
    try:
        obj = json.loads(cleaned)
        return obj if isinstance(obj, dict) else {"items": obj}
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            obj = json.loads(cleaned[start : end + 1])
            return obj if isinstance(obj, dict) else {"items": obj}
        raise


def _extract_item_number(raw_val: Any) -> int | None:
    """Extract leading integer item number whether given as 1, '1', or 'Item 1'."""
    if isinstance(raw_val, bool) or raw_val is None:
        return None
    if isinstance(raw_val, int):
        return raw_val
    match = re.search(r"\d+", str(raw_val))
    return int(match.group(0)) if match else None


def _fmt_num(val: float | None) -> int | float | None:
    if val is None:
        return None
    return int(val) if float(val).is_integer() else round(float(val), 2)


def score_verbatim_rubric_output(scale: str, parsed: dict[str, Any]) -> dict[str, Any]:
    """Aggregate native integer item scores respecting reverse-scored (R) items and
    null / assessable=false / applicable=false / not_done=true / used=false flags.
    Normalizes native_mean to [1.0, 5.0] in Python using RUBRIC_SPECS min/max."""
    spec = RUBRIC_SPECS.get(scale, {"min": 1, "max": 5, "reverse_items": set()})
    min_s = float(spec["min"])
    max_s = float(spec["max"])
    reverse_items: set[int] = set(spec.get("reverse_items") or ())
    native_range = f"{int(min_s)}–{int(max_s)}"

    raw_items = parsed.get("items") or []
    valid_scores: list[float] = []
    normalized_items: list[dict[str, Any]] = []
    rated_notes: list[tuple[float, str]] = []

    for it in raw_items:
        if not isinstance(it, dict):
            continue
        assessable = it.get("assessable")
        applicable = it.get("applicable")
        not_done = it.get("not_done")
        raw_score = it.get("score")

        excluded = (
            raw_score is None
            or assessable is False
            or applicable is False
            or not_done is True
        )
        raw_id = it.get("item") if it.get("item") is not None else it.get("item_number")
        item_num = _extract_item_number(raw_id)
        item_label = str(raw_id if raw_id is not None else "item")

        numeric_score: float | None = None
        adjusted_score: float | None = None
        is_reversed = False
        if not excluded:
            try:
                numeric_score = float(raw_score)
                if item_num is not None and item_num in reverse_items:
                    adjusted_score = (min_s + max_s) - numeric_score
                    is_reversed = True
                else:
                    adjusted_score = numeric_score
                valid_scores.append(adjusted_score)
            except (TypeError, ValueError):
                excluded = True

        evidence = str(it.get("evidence") or "").strip()
        rationale = str(it.get("rationale") or it.get("caps_or_gaps") or it.get("gaps") or "").strip()

        item_record: dict[str, Any] = {
            "item": item_label,
            "score": None if excluded else _fmt_num(adjusted_score),
            "excluded": excluded,
            "flag": (
                "assessable=false" if assessable is False
                else "applicable=false" if applicable is False
                else "not_done=true" if not_done is True
                else None
            ),
            "evidence": evidence,
            "rationale": rationale,
        }
        if is_reversed and not excluded:
            item_record["raw_score"] = _fmt_num(numeric_score)
            item_record["reversed"] = True

        normalized_items.append(item_record)
        if not excluded and adjusted_score is not None and rationale:
            rated_notes.append((adjusted_score, f"{item_label}: {rationale}"))

    # For IPT-AQS, also preserve techniques in normalized_items
    for tech in (parsed.get("techniques") or []):
        if not isinstance(tech, dict):
            continue
        used = tech.get("used")
        t_score = tech.get("score")
        t_excl = t_score is None or used is False
        num_t: float | None = None
        if not t_excl:
            try:
                num_t = float(t_score)
                valid_scores.append(num_t)
            except (TypeError, ValueError):
                t_excl = True
        normalized_items.append(
            {
                "item": f"technique:{tech.get('technique') or tech.get('technique_number')}",
                "score": None if t_excl else _fmt_num(num_t),
                "excluded": t_excl,
                "flag": "used=false" if used is False else None,
                "evidence": str(tech.get("evidence") or "").strip(),
                "rationale": "",
            }
        )

    if not valid_scores:
        return {
            "scale": scale,
            "native_mean": None,
            "native_range": native_range,
            "normalized_score": None,
            "valid_item_count": 0,
            "total_item_count": len(normalized_items),
            "summary_rationale": f"No assessable items observed on {scale} ({native_range}).",
            "items": normalized_items,
        }

    native_mean = sum(valid_scores) / len(valid_scores)
    norm = 1.0 + 4.0 * ((native_mean - min_s) / (max_s - min_s))
    norm_clamped = round(max(1.0, min(5.0, norm)), 2)

    summary_parts: list[str] = [f"Mean {round(native_mean, 2)}/{int(max_s)} ({len(valid_scores)}/{len(normalized_items)} items rated)."]
    if rated_notes:
        rated_notes.sort(key=lambda x: x[0])
        low_note = rated_notes[0][1]
        high_note = rated_notes[-1][1]
        if low_note != high_note:
            summary_parts.append(f"Strongest: {high_note} | Lowest: {low_note}")
        else:
            summary_parts.append(high_note)

    return {
        "scale": scale,
        "native_mean": round(native_mean, 2),
        "native_range": native_range,
        "normalized_score": norm_clamped,
        "valid_item_count": len(valid_scores),
        "total_item_count": len(normalized_items),
        "summary_rationale": " ".join(summary_parts),
        "items": normalized_items,
    }


def extract_scale_from_grouped(grouped_obj: Any, scale: str) -> dict[str, Any] | None:
    """Look up a scale's object inside a grouped JSON response (case-insensitive fallback)."""
    if not isinstance(grouped_obj, dict):
        return None
    if scale in grouped_obj and isinstance(grouped_obj[scale], dict):
        return grouped_obj[scale]
    target = scale.lower()
    for k, v in grouped_obj.items():
        if str(k).strip().lower() == target and isinstance(v, dict):
            return v
    return None


def make_error_score(scale: str, err_note: str) -> dict[str, Any]:
    spec = RUBRIC_SPECS.get(scale, {"min": 1, "max": 5})
    return {
        "scale": scale,
        "normalized_score": None,
        "native_mean": None,
        "native_range": f"{spec['min']}–{spec['max']}",
        "valid_item_count": 0,
        "total_item_count": 0,
        "summary_rationale": err_note,
        "error": err_note,
        "items": [],
    }


def detect_modality(session_row: dict[str, Any], plan_text: str = "") -> str:
    """Route a completed therapy session to CBT/BA, IPT, or Mixed based on interventions & agenda first, then plan."""
    archive = _jload(session_row.get("archive_json"), {})
    summary = _jload(session_row.get("summary_json"), {})
    agenda = _jload(session_row.get("agenda_json"), {})

    tokens: list[str] = []
    for src in (
        summary.get("delivered") or [],
        archive.get("delivered_interventions") or [],
        [o.get("title", "") for o in (agenda.get("objectives") or []) if isinstance(o, dict)],
    ):
        for item in src:
            tokens.append(str(item).lower())

    session_blob = " ".join(tokens)
    cbt_re = r"\b(?:cbt_|ba_|cbt\b|cognitive|behavioral activation|thought|refram|activity scheduling)\b"
    ipt_re = r"\b(?:ipt_|ipt\b|interpersonal|role transition|grief|dispute)\b"
    has_cbt = bool(re.search(cbt_re, session_blob))
    has_ipt = bool(re.search(ipt_re, session_blob))

    if not has_cbt and not has_ipt and plan_text:
        p_blob = plan_text.lower()
        has_cbt = bool(re.search(cbt_re, p_blob))
        has_ipt = bool(re.search(ipt_re, p_blob))

    if has_cbt and has_ipt:
        return "Mixed"
    if has_ipt:
        return "IPT"
    return "CBT"


def modality_scales_for_modality(modality: str) -> tuple[str, ...]:
    if modality == "IPT":
        return IPT_SCALES
    if modality == "Mixed":
        return CBT_SCALES + IPT_SCALES
    return CBT_SCALES


def applicable_scales_for_modality(modality: str) -> tuple[str, ...]:
    return UNIVERSAL_SCALES + modality_scales_for_modality(modality)


def compute_adherence_pct(session_row: dict[str, Any]) -> float:
    """Compute Modality Adherence % deterministically from phase & intervention completion telemetry."""
    phase = str(session_row.get("phase") or "check_in").lower()
    phase_order = {
        "check_in": 0.25,
        "agenda": 0.50,
        "explain_agenda": 0.50,
        "practice": 0.75,
        "work": 0.75,
        "wrap_up": 1.0,
        "closing": 1.0,
    }
    phase_score = phase_order.get(phase, 0.5)

    summary = _jload(session_row.get("summary_json"), {})
    agenda = _jload(session_row.get("agenda_json"), {})
    delivered = summary.get("delivered") or []
    objectives = [o for o in (agenda.get("objectives") or []) if isinstance(o, dict)]
    if objectives:
        step_score = min(1.0, len(delivered) / max(1, len(objectives)))
    else:
        step_score = 1.0 if delivered else 0.75

    return round((0.6 * phase_score + 0.4 * step_score) * 100.0, 1)


def _generate_json_sync(
    prompt: str,
    api_key: str,
    model_id: str | None = None,
    max_attempts: int = 2,
) -> dict[str, Any]:
    """Call Gemini generate_content with JSON MIME type, 16384 max output tokens, and 429 backoff."""
    from google import genai
    from google.genai import types

    target_model = model_id or get_model_id()
    client = genai.Client(api_key=api_key)

    last_exc: Exception | None = None
    for attempt in range(max_attempts):
        try:
            resp = client.models.generate_content(
                model=target_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.1,
                    max_output_tokens=MAX_OUTPUT_TOKENS,
                ),
            )
            return parse_json_robust(getattr(resp, "text", None) or "{}")
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt + 1 < max_attempts:
                err_txt = str(exc)
                delay = 4.0 * (2 ** attempt) if ("429" in err_txt or "RESOURCE_EXHAUSTED" in err_txt) else 1.5
                time.sleep(delay)
    raise last_exc  # type: ignore[misc]


def run_verbatim_rubric_sync(
    scale: str,
    prompt: str,
    api_key: str,
    model_id: str | None = None,
    max_attempts: int = 2,
) -> dict[str, Any]:
    """Run one original rubric prompt verbatim via generate_content with JSON retry + 429 backoff."""
    parsed = _generate_json_sync(prompt, api_key, model_id=model_id, max_attempts=max_attempts)
    return score_verbatim_rubric_output(scale, parsed)


def run_grouped_rubrics_sync(
    scales: tuple[str, ...] | list[str],
    transcript_text: str,
    intake_form: str,
    api_key: str,
    model_id: str | None = None,
    max_attempts: int = 2,
) -> dict[str, dict[str, Any]]:
    """Run a grouped call for all requested scales, then automatically retry ONLY any missing or
    malformed scale(s) individually using their single-scale embedded prompt."""
    scale_list = list(scales)
    grouped_prompt = build_grouped_prompt(scale_list, transcript_text, intake_form)
    results: dict[str, dict[str, Any]] = {}
    missing: list[str] = []

    try:
        parsed_group = _generate_json_sync(grouped_prompt, api_key, model_id=model_id, max_attempts=max_attempts)
        for sc in scale_list:
            sub = extract_scale_from_grouped(parsed_group, sc)
            if sub is not None and isinstance(sub.get("items"), list):
                results[sc] = score_verbatim_rubric_output(sc, sub)
            else:
                missing.append(sc)
    except Exception:  # noqa: BLE001
        missing = list(scale_list)

    for idx, sc in enumerate(missing):
        if idx > 0:
            time.sleep(1.0)
        template = RUBRIC_PROMPTS.get(sc)
        if not template:
            results[sc] = make_error_score(sc, f"Missing embedded rubric prompt for {sc}.")
            continue
        single_prompt = render_verbatim_prompt(template, transcript_text, intake_form)
        try:
            results[sc] = run_verbatim_rubric_sync(sc, single_prompt, api_key, model_id=model_id, max_attempts=max_attempts)
        except Exception as exc:  # noqa: BLE001
            results[sc] = make_error_score(sc, f"Evaluation failed: {type(exc).__name__}: {exc}")

    return results


def submit_gemini_batch(
    requests_payload: list[dict[str, Any]],
    api_key: str,
    display_name: str = "haven-weekly-monitoring",
    model_id: str | None = None,
) -> dict[str, Any]:
    """Submit grouped rubric prompts in a single Gemini Batch API job (inline <18MB or JSONL upload)."""
    from google import genai
    from google.genai import types

    target_model = model_id or get_model_id()
    client = genai.Client(api_key=api_key)

    gen_cfg = {
        "response_mime_type": "application/json",
        "temperature": 0.1,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
    }
    inline_requests = []
    jsonl_entries = []
    for req in requests_payload:
        inline_requests.append(
            {
                "contents": [{"parts": [{"text": req["prompt"]}], "role": "user"}],
                "config": dict(gen_cfg),
            }
        )
        jsonl_entries.append(
            {
                "key": req["key"],
                "request": {
                    "contents": [{"parts": [{"text": req["prompt"]}], "role": "user"}],
                    "generation_config": dict(gen_cfg),
                },
            }
        )

    approx_bytes = len(json.dumps(inline_requests).encode("utf8"))
    if approx_bytes < 18 * 1024 * 1024:
        job = client.batches.create(
            model=target_model,
            src=inline_requests,
            config=types.CreateBatchJobConfig(display_name=display_name),
        )
    else:
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf8") as tmp:
            for entry in jsonl_entries:
                tmp.write(json.dumps(entry) + "\n")
            tmp_path = tmp.name
        try:
            uploaded = client.files.upload(
                file=tmp_path,
                config=types.UploadFileConfig(mime_type="application/jsonl"),
            )
            job = client.batches.create(
                model=target_model,
                src=uploaded.name,
                config=types.CreateBatchJobConfig(display_name=display_name),
            )
        finally:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)

    return {"batch_job_name": job.name, "state": str(getattr(job, "state", "JOB_STATE_PENDING"))}


def poll_gemini_batch(batch_job_name: str, api_key: str) -> dict[str, Any]:
    """Check Gemini Batch API job status and extract raw JSON outputs (inline or JSONL file)."""
    from google import genai

    client = genai.Client(api_key=api_key)
    job = client.batches.get(name=batch_job_name)
    state = str(getattr(job, "state", "JOB_STATE_PENDING"))
    err = getattr(job, "error", None)
    out: dict[str, Any] = {
        "batch_job_name": batch_job_name,
        "state": state,
        "error": str(err) if err else None,
        "results": [],
    }
    if "SUCCEEDED" in state:
        dest = getattr(job, "dest", None)
        inlined = getattr(dest, "inlined_responses", None) or []
        for resp in inlined:
            text = getattr(getattr(resp, "response", None), "text", None)
            if text:
                out["results"].append(parse_json_robust(text))
        file_name = getattr(dest, "file_name", None)
        if not inlined and file_name:
            raw_bytes = client.files.download(file=file_name)
            for line in raw_bytes.decode("utf8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                row = json.loads(line)
                cands = (row.get("response") or {}).get("candidates") or []
                parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                text = parts[0].get("text") if parts else None
                if text:
                    out["results"].append({"key": row.get("key"), "parsed": parse_json_robust(text)})
    return out


def _jload(raw: Any, default: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:
        return default
