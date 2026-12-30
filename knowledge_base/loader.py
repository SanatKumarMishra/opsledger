"""Loader and section-level chunker for OpsLedger Markdown policy documents."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from config import settings


@dataclass(frozen=True)
class PolicyChunk:
    """A single citable section from an operational policy document."""

    chunk_id: str
    doc_id: str
    doc_title: str
    effective_date: str
    status: str
    supersedes: str
    category: str
    section_num: str
    section_title: str
    citation: str
    text: str
    filename: str
    has_conflict_note: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_id": self.chunk_id,
            "doc_id": self.doc_id,
            "doc_title": self.doc_title,
            "effective_date": self.effective_date,
            "status": self.status,
            "supersedes": self.supersedes,
            "category": self.category,
            "section_num": self.section_num,
            "section_title": self.section_title,
            "citation": self.citation,
            "text": self.text,
            "filename": self.filename,
            "has_conflict_note": self.has_conflict_note,
        }


@dataclass
class PolicyDocument:
    """Full parsed policy document with metadata and section chunks."""

    doc_id: str
    title: str
    effective_date: str
    status: str
    supersedes: str
    category: str
    filename: str
    raw_content: str
    chunks: list[PolicyChunk] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "effective_date": self.effective_date,
            "status": self.status,
            "supersedes": self.supersedes,
            "category": self.category,
            "filename": self.filename,
            "section_count": len(self.chunks),
            "chunks": [c.to_dict() for c in self.chunks],
        }


_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)
_SECTION_RE = re.compile(r"^##\s+(\d+(?:\.\d+)?)\s+(.*)$", re.MULTILINE)


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            meta[key.strip().lower()] = val.strip()
    body = text[match.end():]
    return meta, body


def load_policy_documents(docs_dir: Path | None = None) -> tuple[list[PolicyDocument], list[PolicyChunk]]:
    """Load and section-chunk all Markdown policy documents from docs_dir."""
    directory = docs_dir or settings.kb_docs_dir
    if not directory.exists():
        return [], []

    documents: list[PolicyDocument] = []
    all_chunks: list[PolicyChunk] = []

    for md_path in sorted(directory.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8")
        meta, body = _parse_frontmatter(raw)

        doc_id = meta.get("doc_id", md_path.stem.split("_")[0].upper())
        title = meta.get("title", md_path.stem.replace("_", " ").title())
        effective_date = meta.get("effective_date", "2026-01-01")
        status = meta.get("status", "Active")
        supersedes = meta.get("supersedes", "none")
        category = meta.get("category", "Operations")

        matches = list(_SECTION_RE.finditer(body))
        doc_chunks: list[PolicyChunk] = []

        if matches:
            for idx, m in enumerate(matches):
                sec_num = m.group(1).strip()
                sec_title = m.group(2).strip()
                start = m.end()
                end = matches[idx + 1].start() if idx + 1 < len(matches) else len(body)
                sec_body = body[start:end].strip()
                citation = f"{doc_id} §{sec_num}"
                chunk_text = f"{sec_title}: {sec_body}"
                has_conflict = any(
                    kw in chunk_text.lower()
                    for kw in ("conflict", "supersedes", "overrides", "addendum", "precedence")
                )
                chunk = PolicyChunk(
                    chunk_id=f"{doc_id}_S{sec_num.replace('.', '_')}",
                    doc_id=doc_id,
                    doc_title=title,
                    effective_date=effective_date,
                    status=status,
                    supersedes=supersedes,
                    category=category,
                    section_num=sec_num,
                    section_title=sec_title,
                    citation=citation,
                    text=sec_body,
                    filename=md_path.name,
                    has_conflict_note=has_conflict,
                )
                doc_chunks.append(chunk)
                all_chunks.append(chunk)
        else:
            citation = f"{doc_id} §1.0"
            chunk = PolicyChunk(
                chunk_id=f"{doc_id}_S1_0",
                doc_id=doc_id,
                doc_title=title,
                effective_date=effective_date,
                status=status,
                supersedes=supersedes,
                category=category,
                section_num="1.0",
                section_title=title,
                citation=citation,
                text=body.strip(),
                filename=md_path.name,
                has_conflict_note="conflict" in body.lower() or "supersedes" in body.lower(),
            )
            doc_chunks.append(chunk)
            all_chunks.append(chunk)

        documents.append(
            PolicyDocument(
                doc_id=doc_id,
                title=title,
                effective_date=effective_date,
                status=status,
                supersedes=supersedes,
                category=category,
                filename=md_path.name,
                raw_content=raw,
                chunks=doc_chunks,
            )
        )

    return documents, all_chunks
