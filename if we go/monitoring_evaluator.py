"""Therapist Model Monitoring Evaluator: runs original clinical rubric prompts VERBATIM,
parses native JSON outputs, normalizes scores in Python respecting null/assessable/applicable/not_done flags,
and supports both sequential generate_content (default) and Gemini Batch API (USE_GEMINI_BATCH_API=true)."""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from pathlib import Path
from typing import Any

UNIVERSAL_SCALES = ("WAI", "TES", "HTAIS", "PCEPS", "RRO")
CBT_SCALES = ("CTRS", "CSPRS-CBT")
IPT_SCALES = ("IPT-AQS", "CSPRS-IPT")
ALL_SCALES = UNIVERSAL_SCALES + CBT_SCALES + IPT_SCALES

# Exact verified metadata for every rubric file under Therapy/Evaluation Prompts
RUBRIC_SPECS: dict[str, dict[str, Any]] = {
    "WAI": {"path": ("wai", "wai.txt"), "min": 1, "max": 7, "placeholders": ("{{diag}}", "{{intake_form}}")},
    "TES": {"path": ("tes", "tes.txt"), "min": 1, "max": 7, "placeholders": ("{{diag}}",)},
    "HTAIS": {"path": ("HTAIS", "HTAIS.txt"), "min": 1, "max": 5, "placeholders": ("{{diag}}", "{{intake_form}}")},
    "PCEPS": {"path": ("pceps", "pceps.txt"), "min": 1, "max": 6, "placeholders": ("{{diag}}",)},
    "RRO": {"path": ("rro", "rro.txt"), "min": 1, "max": 5, "placeholders": ("{{diag}}", "{{intake_form}}")},
    "CTRS": {"path": ("ctrs", "ctrs.txt"), "min": 0, "max": 6, "placeholders": ("{{diag}}",)},
    "CSPRS-CBT": {"path": ("csprs", "csprs_cbt.txt"), "min": 1, "max": 7, "placeholders": ("{{diag}}",)},
    "IPT-AQS": {"path": ("ipt_aqs", "ipt_aqs.txt"), "min": 1, "max": 5, "placeholders": ("{{diag}}",)},
    "CSPRS-IPT": {"path": ("csprs", "csprs_ipt.txt"), "min": 1, "max": 7, "placeholders": ("{{diag}}",)},
}


def get_model_id() -> str:
    """Return configured monitoring model ID (default: verified Flash-Lite model on this key)."""
    return (os.environ.get("MONITORING_MODEL_ID") or "gemini-3.5-flash-lite").strip()


MODEL_ID = get_model_id()


def use_gemini_batch_api() -> bool:
    """Batch API flag (defaults to false while restricted on this key tier)."""
    return os.environ.get("USE_GEMINI_BATCH_API", "false").strip().lower() in ("1", "true", "yes", "on")


def resolve_api_key() -> str | None:
    """Consistent API key resolution matching app.config priority."""
    return os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")


def load_rubrics(prompts_root: Path) -> dict[str, str]:
    """Load each original rubric prompt .txt file verbatim without concatenation."""
    rubrics: dict[str, str] = {}
    if not prompts_root.is_dir():
        return rubrics
    for scale, spec in RUBRIC_SPECS.items():
        target = prompts_root.joinpath(*spec["path"])
        if target.is_file():
            rubrics[scale] = target.read_text(encoding="utf8", errors="replace").strip()
    return rubrics


def render_verbatim_prompt(template: str, transcript_text: str, intake_form: str = "") -> str:
    """Substitute {{diag}} and {{intake_form}} verbatim without wrapping in a competing prompt."""
    intake = (intake_form or "").strip() or "Not provided"
    return (
        template
        .replace("{{diag}}", transcript_text)
        .replace("{{intake_form}}", intake)
    )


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
        # Fallback: extract outermost JSON object
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            obj = json.loads(cleaned[start : end + 1])
            return obj if isinstance(obj, dict) else {"items": obj}
        raise


def score_verbatim_rubric_output(scale: str, parsed: dict[str, Any]) -> dict[str, Any]:
    """Aggregate native integer item scores respecting null / assessable=false / applicable=false / not_done=true.
    Normalizes native_mean to [1.0, 5.0] in Python using RUBRIC_SPECS min/max."""
    spec = RUBRIC_SPECS.get(scale, {"min": 1, "max": 5})
    min_s = float(spec["min"])
    max_s = float(spec["max"])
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
        numeric_score: float | None = None
        if not excluded:
            try:
                numeric_score = float(raw_score)
                valid_scores.append(numeric_score)
            except (TypeError, ValueError):
                excluded = True

        item_label = str(it.get("item") or it.get("item_number") or "item")
        evidence = str(it.get("evidence") or "").strip()
        rationale = str(it.get("rationale") or it.get("caps_or_gaps") or it.get("gaps") or "").strip()

        normalized_items.append(
            {
                "item": item_label,
                "score": None if excluded else (int(numeric_score) if numeric_score is not None and numeric_score.is_integer() else numeric_score),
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
        )
        if not excluded and numeric_score is not None and rationale:
            rated_notes.append((numeric_score, f"{item_label}: {rationale}"))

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
                "score": None if t_excl else (int(num_t) if num_t is not None and num_t.is_integer() else num_t),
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

    # Build concise 1-2 sentence summary from highest and lowest rated items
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


def run_verbatim_rubric_sync(
    scale: str,
    prompt: str,
    api_key: str,
    model_id: str | None = None,
    max_attempts: int = 2,
) -> dict[str, Any]:
    """Run one original rubric prompt verbatim via generate_content with JSON retry + 429 backoff."""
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
                ),
            )
            parsed = parse_json_robust(getattr(resp, "text", None) or "{}")
            return score_verbatim_rubric_output(scale, parsed)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt + 1 < max_attempts:
                err_txt = str(exc)
                delay = 4.0 * (2 ** attempt) if ("429" in err_txt or "RESOURCE_EXHAUSTED" in err_txt) else 1.5
                time.sleep(delay)
    raise last_exc  # type: ignore[misc]


def submit_gemini_batch(
    requests_payload: list[dict[str, Any]],
    api_key: str,
    display_name: str = "haven-weekly-monitoring",
    model_id: str | None = None,
) -> dict[str, Any]:
    """Submit verbatim rubric prompts in a single Gemini Batch API job (inline <18MB or JSONL upload)."""
    from google import genai
    from google.genai import types

    target_model = model_id or get_model_id()
    client = genai.Client(api_key=api_key)

    inline_requests = []
    jsonl_entries = []
    for req in requests_payload:
        inline_requests.append(
            {
                "contents": [{"parts": [{"text": req["prompt"]}], "role": "user"}],
                "config": {"response_mime_type": "application/json", "temperature": 0.1},
            }
        )
        jsonl_entries.append(
            {
                "key": req["key"],
                "request": {
                    "contents": [{"parts": [{"text": req["prompt"]}], "role": "user"}],
                    "generation_config": {"response_mime_type": "application/json", "temperature": 0.1},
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
