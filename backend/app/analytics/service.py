"""AI-assisted analytics using PRE-TRAINED models through the configured provider - no training, no fine-tuning.

* classify_request: suggests the service type and priority for a free-text request. Falls back to transparent
  keyword rules when no model is configured. A human always confirms.
* analyze_photo: asks a vision-capable model to describe a possible municipal violation in a photo. EXIF
  (including GPS and device data) is stripped and the image downscaled before it leaves the server. The model
  is instructed not to identify, describe or estimate anything about people.
"""

from __future__ import annotations

import base64
import io
import json
import re

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.advisor.providers import ProviderError, get_provider
from app.analytics.models import AiSuggestion
from app.config import get_settings
from app.ops.models import ServiceType

VIOLATION_KINDS = ("illegal_dumping", "building_violation", "encroachment", "graffiti", "damaged_infrastructure",
                   "health_hazard", "illegal_signage", "abandoned_vehicle", "none")
URGENT_WORDS = ("خطر", "حريق", "تسرب", "انهيار", "عاجل", "طوارئ", "كهرباء مكشوفة", "danger", "fire", "leak", "collapse",
                "urgent", "emergency", "exposed wire", "flood", "غرق", "سيول")
JSON_RE = re.compile(r"\{.*\}", re.S)


class AnalyticsUnavailable(RuntimeError):
    pass


def _json(text: str) -> dict:
    m = JSON_RE.search(text or "")
    if not m:
        raise ValueError("model did not return JSON")
    return json.loads(m.group(0))


def _rules(types: list[ServiceType], text: str) -> dict:
    t = text.lower()
    best, best_score = None, 0
    for st in types:
        words = [w.lower() for w in (st.keywords or [])] + [w for w in re.split(r"\W+", f"{st.name_ar} {st.name_en}".lower()) if len(w) > 3]
        score = sum(1 for w in set(words) if w and w in t)
        if score > best_score:
            best, best_score = st, score
    urgent = any(w in t for w in URGENT_WORDS)
    return {"type_key": best.key if best else None, "priority": "high" if urgent else "medium",
            "confidence": round(min(0.9, 0.35 + 0.15 * best_score), 2) if best else 0.0,
            "reason": f"keyword rules matched {best_score} term(s)" + ("; urgent wording" if urgent else "")}


def classify_request(db: Session, text: str, user_id: int | None = None) -> AiSuggestion:
    types = list(db.scalars(select(ServiceType).where(ServiceType.public.is_(True))))
    provider = get_provider(get_settings())
    engine_name = "rules"
    out = None
    if provider is not None:
        catalog = "\n".join(f"- {t.key}: {t.name_en} / {t.name_ar}" for t in types)
        system = ("You route municipal service requests. Reply with JSON only: "
                  '{"type_key": one of the keys or null, "priority": "low"|"medium"|"high", "confidence": 0..1, "reason": short}. '
                  "Judge only the described problem; never infer anything about the person writing.")
        try:
            r = provider.chat(system, [{"role": "user", "content": f"Service types:\n{catalog}\n\nRequest:\n{text[:3000]}"}], [])
            out = _json(r.text)
            if out.get("type_key") not in {t.key for t in types}:
                out["type_key"] = None
            if out.get("priority") not in ("low", "medium", "high"):
                out["priority"] = "medium"
            out["confidence"] = max(0.0, min(1.0, float(out.get("confidence") or 0)))
            engine_name = f"llm:{provider.model}"
        except (ProviderError, ValueError, TypeError, json.JSONDecodeError):
            out = None
    if out is None:
        out = _rules(types, text)
    st = next((t for t in types if t.key == out.get("type_key")), None)
    out["type"] = {"id": st.id, "key": st.key, "name_ar": st.name_ar, "name_en": st.name_en} if st else None
    s = AiSuggestion(kind="classify_request", input_summary=text[:500], output=out, engine=engine_name, requested_by=user_id)
    db.add(s)
    db.flush()
    return s


def sanitize_image(data: bytes, max_side: int = 1024) -> bytes:
    """Re-encode without metadata (drops EXIF/GPS), downscale, convert to JPEG."""
    img = Image.open(io.BytesIO(data))
    img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return buf.getvalue()


def analyze_photo(db: Session, data: bytes, user_id: int | None = None, note: str | None = None) -> AiSuggestion:
    s = get_settings()
    provider = get_provider(s)
    if provider is None:
        raise AnalyticsUnavailable("Photo analysis needs a vision-capable model (set LGOS_LLM_* and optionally LGOS_VISION_MODEL).")
    if s.vision_model:
        provider.model = s.vision_model
    clean = sanitize_image(data)
    b64 = base64.b64encode(clean).decode()
    prompt = ("Look at this photo taken by a municipal inspector. Reply with JSON only: "
              f'{{"kind": one of {list(VIOLATION_KINDS)}, "confidence": 0..1, "description": one sentence about the '
              'object/place only, "severity": 1|2|3}. Do NOT identify, describe or estimate anything about any person '
              "(no faces, age, gender, clothing, plates). If unsure, use kind \"none\"."
              + (f" Inspector note: {note[:300]}" if note else ""))
    if provider.name == "anthropic":
        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}},
                   {"type": "text", "text": prompt}]
    else:
        content = [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]
    try:
        r = provider.chat("You assist municipal inspectors. Output JSON only.", [{"role": "user", "content": content}], [])
        out = _json(r.text)
    except (ProviderError, ValueError, json.JSONDecodeError) as e:
        raise AnalyticsUnavailable(f"The model could not analyse the photo: {e}") from e
    if out.get("kind") not in VIOLATION_KINDS:
        out["kind"] = "none"
    out["confidence"] = max(0.0, min(1.0, float(out.get("confidence") or 0)))
    out["severity"] = int(out.get("severity") or 1) if str(out.get("severity", "1")).isdigit() else 1
    out["image_bytes_sent"] = len(clean)
    sug = AiSuggestion(kind="photo_violation", input_summary=note, output=out, engine=f"llm:{provider.model}", requested_by=user_id)
    db.add(sug)
    db.flush()
    return sug
