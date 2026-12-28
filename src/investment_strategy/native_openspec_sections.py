"""Canonical OpenSpec requirement parsing."""

from __future__ import annotations

import re

_REQ_HEADING = re.compile(rb"(?m)^### Requirement: ([^\r\n]+)\n")


_SECTION_HEADING = re.compile(rb"(?m)^## ([^\r\n]+)\n")


def _requirement_blocks(body: bytes) -> dict[bytes, bytes] | None:
    headings = list(_REQ_HEADING.finditer(body))
    if not headings or body[: headings[0].start()].strip():
        return None
    blocks = {}
    for index, heading in enumerate(headings):
        name = heading[1]
        end = headings[index + 1].start() if index + 1 < len(headings) else len(body)
        block = body[heading.end() : end].rstrip(b"\n")
        if (
            name != b" ".join(name.split())
            or name in blocks
            or not block.strip()
            or re.search(rb"(?m)^#{1,3}(?: |$)", block) is not None
        ):
            return None
        blocks[name] = block
    return blocks


def _canonical_sections(body: bytes) -> tuple[bytes, dict[bytes, bytes]] | None:
    headings = list(_SECTION_HEADING.finditer(body))
    if (
        b"\r" in body
        or len(headings) != 2
        or [heading[1] for heading in headings] != [b"Purpose", b"Requirements"]
        or re.fullmatch(rb"# [^\n]+\n\n", body[: headings[0].start()]) is None
    ):
        return None
    purpose = body[: headings[1].start()].rstrip(b"\n")
    if not body[headings[0].end() : headings[1].start()].strip():
        return None
    requirements = _requirement_blocks(body[headings[1].end() :])
    return None if requirements is None else (purpose, requirements)
