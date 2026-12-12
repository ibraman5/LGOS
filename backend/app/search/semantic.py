"""Semantic search over institutional knowledge (pgvector), permission-filtered.

Embeddings come from a pre-trained embedding model behind an OpenAI-compatible /embeddings endpoint
(LGOS_EMBED_MODEL). Without one, a built-in *lexical* hashing embedder is used (Arabic-normalised token and
bigram hashing) so the feature still works offline - it matches words, not meaning, and is labelled as such.
If the database has no `vector` extension the table does not exist and callers fall back to full-text search.
"""

from __future__ import annotations

import hashlib
import math
import re

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.authz import Principal

HASH_DIM = 384
HASH_MODEL = f"lexical-hash-{HASH_DIM}"
DIACRITICS = re.compile(r"[ً-ْـ]")
TOKEN = re.compile(r"[\w؀-ۿ]+")


def normalize(t: str) -> str:
    t = DIACRITICS.sub("", t.lower())
    return t.translate(str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي"}))


def _hash_embed(t: str) -> list[float]:
    toks = [w[2:] if w.startswith("ال") and len(w) > 4 else w for w in TOKEN.findall(normalize(t))]
    feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False)]
    v = [0.0] * HASH_DIM
    for f in feats:
        h = int.from_bytes(hashlib.blake2b(f.encode(), digest_size=8).digest(), "big")
        v[h % HASH_DIM] += 1.0 if (h >> 63) & 1 else -1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def model_name() -> str:
    return get_settings().embed_model or HASH_MODEL


def embed(texts: list[str]) -> list[list[float]]:
    s = get_settings()
    if not s.embed_model:
        return [_hash_embed(t) for t in texts]
    base = (s.embed_base_url or s.llm_base_url).rstrip("/")
    key = s.embed_api_key or s.llm_api_key
    r = httpx.post(f"{base}/embeddings", json={"model": s.embed_model, "input": texts},
                   headers={"Authorization": f"Bearer {key}"} if key else {}, timeout=s.llm_timeout_seconds)
    r.raise_for_status()
    return [d["embedding"] for d in sorted(r.json()["data"], key=lambda d: d["index"])]


def available(db: Session) -> bool:
    return db.execute(text("SELECT to_regclass('semantic_chunks') IS NOT NULL")).scalar() is True


def _vec(v: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in v) + "]"


def _documents(db: Session) -> list[dict]:
    from app.judiciary.models import Regulation
    from app.memory.models import Decision, Directive, Lesson
    from app.projects.models import Project
    docs = []
    for d in db.scalars(select(Decision).where(Decision.status.in_(("approved", "proposed", "superseded")))):
        docs.append({"type": "decision", "id": d.id, "unit_id": None, "title": f"{d.ref} {d.title}",
                     "text": f"{d.title}\n{d.context}\n{d.decision_text}\n{d.rationale}"})
    for le in db.scalars(select(Lesson)):
        docs.append({"type": "lesson", "id": le.id, "unit_id": None, "title": le.title, "text": f"{le.title}\n{le.body}"})
    for x in db.scalars(select(Directive)):
        docs.append({"type": "directive", "id": x.id, "unit_id": x.unit_id, "title": x.ref, "text": x.text})
    for r in db.scalars(select(Regulation).where(Regulation.status == "enacted")):
        docs.append({"type": "regulation", "id": r.id, "unit_id": None, "title": f"{r.ref} {r.title_en}",
                     "text": f"{r.title_ar}\n{r.title_en}\n{r.body}"})
    for pr in db.scalars(select(Project)):
        docs.append({"type": "project", "id": pr.id, "unit_id": pr.unit_id, "title": f"{pr.code} {pr.name_en}",
                     "text": f"{pr.name_ar}\n{pr.name_en}\n{pr.risk_notes or ''}"})
    return docs


def reindex(db: Session, batch: int = 64) -> dict:
    if not available(db):
        return {"indexed": 0, "skipped": 0, "mode": "unavailable"}
    model = model_name()
    have = {(t, i): h for t, i, h in db.execute(text(
        "SELECT entity_type, entity_id, content_hash FROM semantic_chunks WHERE model = :m"), {"m": model})}
    todo = []
    for d in _documents(db):
        h = hashlib.sha256(d["text"].encode()).hexdigest()
        if have.get((d["type"], d["id"])) != h:
            todo.append((d, h))
    for i in range(0, len(todo), batch):
        part = todo[i:i + batch]
        vecs = embed([d["text"][:6000] for d, _ in part])
        for (d, h), v in zip(part, vecs, strict=True):
            db.execute(text("""
                INSERT INTO semantic_chunks (entity_type, entity_id, unit_id, title, chunk, model, content_hash, embedding)
                VALUES (:t, :i, :u, :title, :chunk, :m, :h, CAST(:v AS vector))
                ON CONFLICT (entity_type, entity_id, model) DO UPDATE
                  SET unit_id = EXCLUDED.unit_id, title = EXCLUDED.title, chunk = EXCLUDED.chunk,
                      content_hash = EXCLUDED.content_hash, embedding = EXCLUDED.embedding, indexed_at = now()
            """), {"t": d["type"], "i": d["id"], "u": d["unit_id"], "title": d["title"][:500], "chunk": d["text"][:6000],
                   "m": model, "h": h, "v": _vec(v)})
    db.commit()
    return {"indexed": len(todo), "skipped": len(have) - len([1 for d, _ in todo if (d["type"], d["id"]) in have]),
            "mode": model}


PERM = {"decision": "memory.read", "lesson": "memory.read", "directive": "memory.read", "regulation": None,
        "project": "projects.read"}


def allowed(p: Principal, etype: str, unit_id: int | None) -> bool:
    perm = PERM.get(etype)
    if perm is None:
        return True
    if not p.has_any(perm):
        return False
    return p.can(perm, unit_id=unit_id) if unit_id else True


def search(db: Session, p: Principal, q: str, k: int = 8) -> dict:
    if not available(db):
        return {"mode": "unavailable", "results": []}
    model = model_name()
    v = embed([q])[0]
    rows = db.execute(text("""
        SELECT entity_type, entity_id, unit_id, title, left(chunk, 300) AS snippet, 1 - (embedding <=> CAST(:v AS vector)) AS score
        FROM semantic_chunks WHERE model = :m ORDER BY embedding <=> CAST(:v AS vector) LIMIT 60
    """), {"v": _vec(v), "m": model}).mappings().all()
    out = [dict(r) | {"score": round(float(r["score"]), 3)} for r in rows if allowed(p, r["entity_type"], r["unit_id"])]
    return {"mode": "lexical" if model == HASH_MODEL else "semantic", "model": model, "results": out[:k]}
