"""Shared Markdown parsing and PDF checks for print materials."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

ESTIMATED_DURATION_RE = re.compile(
    r"(?:预计|预估|估计|建议|参考)(?:完成(?:时间|时长)?|用时|时长|耗时|学习时间)"
    r"|(?:预计|预估|估计)(?:需要|约需|大约|约|需|用)?[：:\s]*(?:[\d一二三四五六七八九十半两]+)"
    r"[^。\n]{0,12}(?:分钟|小时|秒|分完成)"
)
INTERNAL_ID_RE = re.compile(r"\[(Q\d{2,3})\]")
QUESTION_PREFIX = rf"[ \t]*(?:[-*][ \t]*)?{INTERNAL_ID_RE.pattern}[ \t]+"
QUESTION_MARKER_RE = re.compile(rf"^{QUESTION_PREFIX}(.+)$")
QUESTION_RE = re.compile(
    rf"(?:^|(?<!\\)\||<br[ \t]*/?>){QUESTION_PREFIX}"
    r"(.+?)(?=[ \t]*(?:(?<!\\)\||<br[ \t]*/?>)|$)",
    re.MULTILINE,
)
H1_RE = re.compile(r"^#\s+\S.*$", re.MULTILINE)


def markdown_title(text: str, label: str) -> str:
    headings = H1_RE.findall(text)
    if len(headings) != 1:
        raise RuntimeError(f"{label} must contain exactly one level-1 heading")
    return headings[0][2:].strip()


def question_items(text: str, label: str) -> list[tuple[str, str]]:
    items = [(match.group(1), match.group(2).strip()) for match in QUESTION_RE.finditer(text)]
    if not items:
        raise RuntimeError(f"{label} must contain at least one [Q01] answerable item")
    identifiers = [identifier for identifier, _payload in items]
    duplicates = sorted({item for item in identifiers if identifiers.count(item) > 1})
    if duplicates:
        raise RuntimeError(f"{label} contains duplicate question ids: {duplicates}")
    expected = [f"Q{number:02d}" for number in range(1, len(identifiers) + 1)]
    if identifiers != expected:
        raise RuntimeError(f"{label} question ids must be continuous: expected={expected}")
    return items


def meaningful_answer(payload: str) -> bool:
    cleaned = re.sub(r"[*_`#>\s:：;；,.，。()（）\[\]-]+", "", payload)
    return bool(re.search(r"[0-9A-Za-z\u4e00-\u9fff]", cleaned))


def pdfinfo(path: Path) -> tuple[int, float, float]:
    output = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, check=True).stdout
    pages_match = re.search(r"^Pages:\s+(\d+)$", output, re.MULTILINE)
    size_match = re.search(
        r"^Page size:\s+([\d.]+)\s+x\s+([\d.]+)\s+pts",
        output,
        re.MULTILINE,
    )
    if not pages_match or not size_match:
        raise RuntimeError(f"could not parse pdfinfo output for {path}")
    return int(pages_match.group(1)), float(size_match.group(1)), float(size_match.group(2))


def pdf_text(path: Path, first_page: int | None = None, last_page: int | None = None) -> str:
    command = ["pdftotext", "-layout"]
    if first_page is not None:
        command.extend(["-f", str(first_page)])
    if last_page is not None:
        command.extend(["-l", str(last_page)])
    command.extend([str(path), "-"])
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout


def normalized_pdf_text(text: str) -> str:
    return re.sub(r"\s+", "", text)


def pdf_page_bodies(text: str, filename: str, pages: int) -> list[str]:
    """Check each Poppler page's footer and exclude it from content checks."""
    page_texts = text.removesuffix("\f").split("\f")
    if len(page_texts) != pages:
        raise RuntimeError(f"{filename} extracted {len(page_texts)} pages, expected {pages}")
    bodies = []
    for number, page_text in enumerate(page_texts, start=1):
        footer = normalized_pdf_text(f"{filename} | 第 {number} 页 / 共 {pages} 页")
        body = normalized_pdf_text(page_text)
        if footer not in body:
            raise RuntimeError(f"{filename} page {number} is missing its filename and page footer")
        bodies.append(body.replace(footer, ""))
    return bodies
