"""Repository text only. Hash raw bytes and locate quotes without newline conversion."""
from __future__ import annotations

import re
from collections import deque
from pathlib import Path, PureWindowsPath

from ..canonical import canonical_bytes, canonical_text, sha256_hex

SENSITIVE = re.compile(r"\.env|credentials\.|private.*key|token|secret|^\.git$", re.I)
PRIORITY = re.compile(r"\b(shall|must|require[ds]?|acceptance|constraint|gate|module|slot)\b", re.I)


def local(root: Path, rel: str) -> Path:
    if not isinstance(rel, str) or not rel or re.search(r"[:\\\x00-\x1f]", rel):
        raise ValueError("path: use a repository-relative path with forward slashes")
    root = root.resolve(strict=True)
    path = root
    for part in rel.split("/"):
        if (not part or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
                or SENSITIVE.search(part)):
            raise ValueError("path: remove unsafe, reserved or sensitive components")
        path /= part
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("path: use a direct file inside the repository, without links")
    return path


def read(root: Path, rel: str, suffixes=(".json",)) -> bytes:
    path = local(root, rel)
    if path.suffix.lower() not in suffixes or not path.is_file():
        raise ValueError(f"{rel}: provide an existing local {'/'.join(suffixes)} file")
    if path.stat().st_size > 16 * 1024 * 1024:
        raise ValueError(f"{rel}: split files larger than 16 MiB")
    return path.read_bytes()


def index(root: Path, sources: dict[str, str], byte_budget: int) -> tuple[list, list]:
    """Round-robin by source, normative lines first. Paragraphs are nonblank lines, 1-based."""
    if not isinstance(sources, dict) or not 5 <= len(sources) <= 20:
        raise ValueError("sources: provide 5–20 English files keyed by unique source id")
    if byte_budget <= 0:
        raise ValueError("budget: allow room for the fixed instructions, schema and catalog")
    manifest, queues, seen = [], [], {}
    for sid, rel in sorted(sources.items()):
        if not re.fullmatch(r"[a-z][a-z0-9-]{1,63}", sid):
            raise ValueError("source id: use lowercase nf-source ids of length 2–64")
        raw = read(root, rel, (".md", ".txt"))
        sha = sha256_hex(raw)
        record = {"id": sid, "path": rel, "sha256": sha}
        manifest.append(record)
        if sha in seen:
            record["duplicate_of"] = seen[sha]
            continue
        seen[sha] = sid
        text = raw.decode("utf-8")
        if "\x00" in text or not text.strip():
            raise ValueError(f"{sid}: provide nonempty UTF-8 text")
        # Split long lines but keep absolute Unicode code point offsets in the original.
        priority, other = deque(), deque()
        number = total = 0
        retained = [0, 0]
        for line in re.finditer(r"[^\r\n]+", text):
            if not line[0].strip():
                continue
            number += 1
            for start in range(line.start(), line.end(), 2048):
                chunk = text[start:min(start + 2048, line.end())]
                total += 1
                tier = 0 if PRIORITY.search(chunk) else 1
                # Bound the working set even for millions of short lines. Rank before packing.
                if retained[tier] < byte_budget:
                    queue = priority if tier == 0 else other
                    queue.append((number, start, chunk))
                    retained[tier] += 48 + len(chunk.encode())
        priority.extend(other)
        queues.append((record, priority))
        record.update(paragraphs=number, chunks=total, selected=0)
    if len(queues) < 5:
        raise ValueError("sources: provide at least five distinct file hashes after deduplication")
    selected = []
    while queues and byte_budget >= 48:
        for record, queue in queues:
            paragraph, start, text = queue.popleft()
            item = {"source_id": record["id"], "paragraph": paragraph, "start": start, "text": text}
            # The chunk JSON sits inside the Responses input string. Count the second
            # layer of escaping and one comma, excluding the surrounding string quotes.
            size = len(canonical_bytes(canonical_text(item))) - 1
            if size <= byte_budget:
                byte_budget -= size
                selected.append(item)
                record["selected"] += 1
        queues = [(r, q) for r, q in queues if q]
    if any(r.get("selected") == 0 for r in manifest):
        raise ValueError("budget: increase input limit to include chunks from every distinct file")
    return manifest, selected


def locate(ref: dict, chunks: list, manifest: list, field: str) -> dict:
    """Require one exact quote in the selected source paragraph. Never trust generated offsets."""
    sid, paragraph, quote = ref["source_id"], ref["paragraph"], ref["quote"]
    hits = []
    for chunk in chunks:
        if (sid, paragraph) != (chunk["source_id"], chunk["paragraph"]):
            continue
        pos = chunk["text"].find(quote)
        if pos >= 0:
            left = chunk["text"][:pos].rstrip()
            right = chunk["text"][pos + len(quote):].lstrip()
            if ((left and left[-1] not in ".?!") or (right and not quote.endswith((".", "?", "!")))):
                raise ValueError(f"{field}: quote a complete sentence or line, not a fragment")
            hits.append(chunk["start"] + pos)
            if chunk["text"].find(quote, pos + 1) >= 0:
                hits.append(None)
    if len(hits) != 1 or not quote.strip():
        raise ValueError(f"{field}: cite a unique verbatim quote from an indexed source_id/paragraph")
    src = next(r for r in manifest if r["id"] == sid)
    return {**ref, "path": src["path"], "sha256": src["sha256"],
            "start": hits[0], "end": hits[0] + len(quote)}
