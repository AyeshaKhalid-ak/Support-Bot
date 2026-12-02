"""
chunker.py — Split documents into embeddable chunks.

Strategy:
  - Split on section headings first (##, ###, bold lines)
  - Then split large sections into sliding-window chunks
  - Each chunk: ~400 tokens with 50-token overlap
  - Preserve source metadata (doc name, section title) per chunk

Why 400 tokens: Voyage AI voyage-2 context window is 4096 tokens.
400 is a good balance — enough context per chunk without diluting similarity.
"""

import re
from typing import List


CHUNK_SIZE_CHARS = 1600   # ~400 tokens at avg 4 chars/token
CHUNK_OVERLAP_CHARS = 200  # ~50 token overlap


def chunk_document(text: str, source_doc: str) -> List[dict]:
    """
    Split a document into chunks ready for embedding.

    Returns:
        List of dicts: {"text": str, "source_doc": str, "section": str, "chunk_index": int}
    """
    # Split by section headings
    sections = _split_by_headings(text)

    chunks = []
    chunk_index = 0

    for section_title, section_text in sections:
        section_chunks = _sliding_window(section_text)
        for chunk_text in section_chunks:
            if len(chunk_text.strip()) < 50:  # Skip near-empty chunks
                continue
            chunks.append({
                "text": chunk_text.strip(),
                "source_doc": source_doc,
                "section": section_title or "General",
                "chunk_index": chunk_index,
            })
            chunk_index += 1

    return chunks


def _split_by_headings(text: str) -> List[tuple]:
    """
    Split text into (section_title, section_text) tuples by heading patterns.
    Handles Markdown headings (##, ###) and bold lines (**Title**).
    """
    # Patterns that indicate a new section
    heading_pattern = re.compile(
        r"^(#{1,3}\s+.+|"         # ## Heading
        r"\*\*[A-Z][^*]{3,60}\*\*|"  # **BOLD TITLE**
        r"[A-Z][A-Z\s]{5,40}:?\s*$)", # ALL CAPS HEADING
        re.MULTILINE,
    )

    matches = list(heading_pattern.finditer(text))

    if not matches:
        return [("General", text)]

    sections = []
    for i, match in enumerate(matches):
        title = match.group(0).strip().lstrip("#").strip("*").strip()
        start = match.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        section_text = text[start:end].strip()
        if section_text:
            sections.append((title, section_text))

    # Include any text before the first heading
    if matches[0].start() > 0:
        preamble = text[:matches[0].start()].strip()
        if preamble:
            sections.insert(0, ("Introduction", preamble))

    return sections


def _sliding_window(text: str) -> List[str]:
    """
    Split text into overlapping chunks of CHUNK_SIZE_CHARS characters.
    Tries to break at sentence boundaries.
    """
    if len(text) <= CHUNK_SIZE_CHARS:
        return [text]

    chunks = []
    start = 0

    while start < len(text):
        end = start + CHUNK_SIZE_CHARS

        if end >= len(text):
            chunks.append(text[start:])
            break

        # Try to break at a sentence boundary (. ! ?) near the end of the window
        break_pos = _find_sentence_break(text, end - 200, end)
        if break_pos:
            chunks.append(text[start:break_pos])
            start = break_pos - CHUNK_OVERLAP_CHARS
        else:
            # No sentence break found — split at word boundary
            space_pos = text.rfind(" ", start, end)
            split_at = space_pos if space_pos > start else end
            chunks.append(text[start:split_at])
            start = split_at - CHUNK_OVERLAP_CHARS

        if start < 0:
            start = 0

    return [c for c in chunks if len(c.strip()) >= 50]


def _find_sentence_break(text: str, search_from: int, search_to: int) -> int:
    """Find the last sentence-ending punctuation in the given range."""
    for i in range(min(search_to, len(text)) - 1, max(search_from, 0) - 1, -1):
        if text[i] in ".!?" and (i + 1 >= len(text) or text[i + 1] in " \n"):
            return i + 1
    return 0
