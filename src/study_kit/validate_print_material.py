#!/usr/bin/env python3
"""Validate shared print Markdown, DOCX and PDF contracts.

Domain-specific handout checks can be supplied via ``extra_checker`` when
calling ``check_markdown_pair``. Content accuracy and source completeness
always require independent review.
"""

from __future__ import annotations

import argparse
import re
import subprocess
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.table import Table

from .print_validation_common import (
    ESTIMATED_DURATION_RE,
    INTERNAL_ID_RE,
    QUESTION_RE,
    markdown_title,
    meaningful_answer,
    normalized_pdf_text,
    pdf_page_bodies,
    pdf_text,
    pdfinfo,
    question_items,
)
from .render_docx_print import (
    CHINESE_SECTION_RE,
    DEFAULT_DOCX_FONT,
    DocxFontConfig,
    FRACTION_RE,
    MATCHING_TABLE_MARKER,
    PAGE_ORIENTATIONS,
    PINYIN_RE,
    UNNUMBERED_QUESTIONS_MARKER,
    markdown_table,
    previous_nonempty_line,
    validate_section_layout,
)


DEFAULT_A4_POINTS: tuple[float, float] = (595.28, 841.89)
DEFAULT_A4_TOLERANCE: float = 2.0
DEFAULT_ODD_PAGE_EXEMPT_MARKERS = ("最低量",)
DEFAULT_MATERIAL_PROFILES: dict[str, str] = {
    "general": "standard",
    "chinese": "standard",
    "math": "standard",
    "english": "english",
    "science": "standard",
    "geography": "english",
}
TEMPLATE_RE = re.compile(r"\{\{[^{}]+\}\}")
UNFINISHED_LINE_RE = re.compile(
    r"^\s*(?:[-*]\s*)?(?:TBD|TODO|待补|待定|待填写|\.\.\.|……)\s*[。.!！]?\s*$",
    re.IGNORECASE | re.MULTILINE,
)
ANSWER_LINE_RE = re.compile(r"(?:^[ \t]*|(?<=\|)[ \t]*)(?:答案|参考答案|正确答案)\s*[:：]", re.MULTILINE)
SOURCE_FACE_RE = re.compile(r"原稿第\s*(\d+)\s*页\s*·\s*(正面|背面)")
FORBIDDEN_CHINESE_TEXTBOOK_GLYPHS = {
    "緌": "《蝉》必须使用教材简体 U+2E26B（左“纟”右“委”），不得使用 U+7DCC“緌”",
}
UNICODE_SUPERSCRIPT_RE = re.compile(r"[⁰¹²³⁴⁵⁶⁷⁸⁹ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻ⁺⁻⁼⁽⁾]+")
UNBRACED_MULTI_EXP_RE = re.compile(r"\^[0-9]{2,}")

MarkdownExtraChecker = Callable[[Path, Path, str, str, list[str]], list[str]]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate one print material.")
    parser.add_argument("--material-type", choices=sorted(DEFAULT_MATERIAL_PROFILES), required=True)
    parser.add_argument("--content-type", choices=sorted(DEFAULT_MATERIAL_PROFILES), help="Override the Markdown content checks.")
    parser.add_argument("--reference-only", action="store_true", help="Allow reference Markdown without questions.")
    parser.add_argument("--source-md", type=Path, required=True)
    parser.add_argument("--answer-md", type=Path, required=True)
    parser.add_argument("--docx", type=Path, required=True)
    parser.add_argument("--pdf", type=Path, required=True)
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument(
        "--odd-page-exempt-markers",
        nargs="*",
        action="extend",
        help="Replace the markers that suppress odd-page warnings. Pass no values to always warn on odd page counts.",
    )
    parser.add_argument(
        "--ignore-term",
        action="append",
        default=[],
        help="Optional header text (e.g., student name) ignored during blank-page checks.",
    )
    return parser.parse_args()


def run_command(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def require_file(path: Path) -> Path:
    path = path.resolve()
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(f"missing or empty file: {path}")
    return path


def check_markdown_pair(
    source: Path,
    answer: Path,
    material_type: str,
    *,
    content_type: str | None = None,
    reference_only: bool = False,
    extra_checker: MarkdownExtraChecker | None = None,
    forbidden_glyphs: Mapping[str, str] | None = None,
) -> list[str]:
    source = require_file(source)
    answer = require_file(answer)
    source_text = source.read_text(encoding="utf-8")
    answer_text = answer.read_text(encoding="utf-8")
    resolved_content_type = content_type or material_type
    glyph_rules = FORBIDDEN_CHINESE_TEXTBOOK_GLYPHS if forbidden_glyphs is None else forbidden_glyphs

    markdown_title(source_text, "child Markdown")
    markdown_title(answer_text, "answer Markdown")
    for label, text in (("child Markdown", source_text), ("answer Markdown", answer_text)):
        if TEMPLATE_RE.search(text):
            raise RuntimeError(f"{label} contains an unreplaced template placeholder")
        if UNFINISHED_LINE_RE.search(text):
            raise RuntimeError(f"{label} contains an unfinished placeholder line")
        if ESTIMATED_DURATION_RE.search(text):
            raise RuntimeError(f"{label} must not contain estimated completion times")
        lines = text.splitlines()
        table_end = 0
        for index, line in enumerate(lines):
            if index < table_end:
                continue
            table = markdown_table(lines, index)
            if table is not None:
                _rows, table_end = table
            elif line.strip().startswith("|"):
                raise RuntimeError(f"{label} table row is missing its header and separator")
        if resolved_content_type == "chinese":
            for glyph, message in glyph_rules.items():
                if glyph in text:
                    raise RuntimeError(f"{label} contains forbidden textbook glyph {glyph}: {message}")
        if resolved_content_type == "math":
            sup_match = UNICODE_SUPERSCRIPT_RE.search(text)
            if sup_match:
                raise RuntimeError(
                    f"{label} contains Unicode superscript '{sup_match.group(0)}'; "
                    "write exponents in formal LaTeX format using '^' (e.g. x^2, 3^a, 3^{2a-b})"
                )
            multi_exp = UNBRACED_MULTI_EXP_RE.search(text)
            if multi_exp:
                raise RuntimeError(
                    f"{label} contains unbraced multi-character exponent '{multi_exp.group(0)}'; "
                    "enclose multi-character exponents in braces (e.g. x^{12}, 3^{2a-b})"
                )

    if ANSWER_LINE_RE.search(source_text):
        raise RuntimeError("child Markdown contains an explicit answer line")

    if re.search(r"首字(?!母)", source_text):
        raise RuntimeError(
            "child Markdown must not target fixed positions like 首字; "
            "mark the actual character with 〔x〕 underlining instead"
        )
    # English source texts can contain prices such as "$50" and "$10 gift card".
    delimiter_text = source_text
    if resolved_content_type == "english":
        delimiter_text = re.sub(r"(?<!\w)\$[0-9]+\b", "", source_text)
    if "$" in delimiter_text:
        raise RuntimeError(
            "child Markdown must not contain raw LaTeX math delimiter '$'; "
            "use plain Unicode math symbols instead"
        )
    cleaned_source_text = QUESTION_RE.sub("", source_text)
    if INTERNAL_ID_RE.search(cleaned_source_text):
        raise RuntimeError(
            "child Markdown must not contain internal '[Qxx]' format outside question markers"
        )
    source_items = (
        []
        if reference_only and not QUESTION_RE.search(source_text)
        else question_items(source_text, "child Markdown")
    )
    for identifier, payload in source_items:
        if INTERNAL_ID_RE.search(payload):
            raise RuntimeError(
                f"child Markdown question prompt must not reference internal '[Qxx]' format: {identifier}"
            )
    for line in source_text.splitlines():
        clean_line = re.sub(r"^\s*[*+-]\s+", "", line)
        clean_line = re.sub(r"\*\*[^*]+\*\*", "", clean_line)
        if "*" in clean_line:
            raise RuntimeError(
                f"child Markdown contains raw single asterisk '*' which renders as literal text: {line.strip()}"
            )
    if resolved_content_type == "math":
        no_code = re.sub(r"`[^`]+`", "", source_text)
        no_links_or_images = re.sub(r"!\[[^\]]*\]\([^)]+\)", "", no_code)
        no_links_or_images = re.sub(r"\[[^\]]*\]\([^)]+\)", "", no_links_or_images)
        raw_slash = FRACTION_RE.search(no_links_or_images)
        if raw_slash:
            raise RuntimeError(
                f"child Markdown contains raw slash fraction '{raw_slash.group(0)}' outside inline code. "
                "Fractions must be enclosed in inline code backticks (e.g. `1/x`, `1/5`) to render as native stacked fractions."
            )
    if resolved_content_type == "chinese":
        for identifier, payload in source_items:
            if "注音" in payload and "〔" not in payload:
                raise RuntimeError(
                    "Chinese 注音 question must mark target characters with "
                    f"〔x〕 underlining: {identifier}"
                )
    answer_items = (
        []
        if reference_only and not QUESTION_RE.search(answer_text)
        else question_items(answer_text, "answer Markdown")
    )
    source_ids = [identifier for identifier, _payload in source_items]
    answer_ids = [identifier for identifier, _payload in answer_items]
    if source_ids != answer_ids:
        raise RuntimeError(
            f"question ids must match in the same order: child={source_ids}, answer={answer_ids}"
        )
    blank_answers = [
        identifier
        for identifier, payload in answer_items
        if not meaningful_answer(payload)
    ]
    if blank_answers:
        raise RuntimeError(f"answer Markdown has blank answers: {blank_answers}")

    messages = [f"MARKDOWN OK: {len(source_ids)} paired question(s)"]
    if extra_checker is not None:
        messages.extend(extra_checker(source, answer, source_text, answer_text, source_ids))
    return messages


def check_docx(path: Path, expected_title: str, *, font: DocxFontConfig = DEFAULT_DOCX_FONT) -> list[str]:
    path = require_file(path)
    doc = Document(path)
    if not doc.sections:
        raise RuntimeError(f"{path} has no document section")
    for section in doc.sections:
        validate_section_layout(section)
        available = section.page_width - section.left_margin - section.right_margin
        for table in (block for block in section.iter_inner_content() if isinstance(block, Table)):
            grid_width = sum(column.width for column in table.columns)
            if grid_width > available + 635:
                raise RuntimeError(f"{path} contains a table wider than the text area")
            if table.rows[0]._tr.find("w:trPr/w:tblHeader", table.rows[0]._tr.nsmap) is None:
                raise RuntimeError(f"{path} table is missing its explicit header repeat setting")
            for row in table.rows:
                if abs(sum(cell.width for cell in row.cells) - grid_width) > 635:
                    raise RuntimeError(f"{path} table cell widths disagree with its column grid")

    normal = doc.styles["Normal"]
    if normal.font.name != font.name:
        raise RuntimeError(f"{path} Normal style font is not {font.name}")
    if normal.font.size is None or normal.font.size.pt != font.size_pt:
        raise RuntimeError(f"{path} Normal style font size is not {font.size_pt:g} pt")
    if normal.paragraph_format.line_spacing != 1.2:
        raise RuntimeError(f"{path} Normal style line spacing is not 1.2")
    if expected_title not in "\n".join(paragraph.text for paragraph in doc.paragraphs):
        raise RuntimeError(f"{path} is missing the Markdown title")
    return [f"DOCX OK: {path} (A4, {font.name} {font.size_pt:g} pt, 1.2 倍行距)"]


def check_pdf_page_layout(
    path: Path,
    pages: int,
    source_text: str,
    *,
    a4_points: tuple[float, float] = DEFAULT_A4_POINTS,
    tolerance: float = DEFAULT_A4_TOLERANCE,
) -> None:
    a4_width, a4_height = a4_points
    expected = []
    orientation = WD_ORIENT.PORTRAIT
    for line in map(str.strip, source_text.splitlines()):
        if line in PAGE_ORIENTATIONS:
            orientation = PAGE_ORIENTATIONS[line]
        elif line and not line.startswith("<!--") and (not expected or expected[-1] != orientation):
            expected.append(orientation)

    info = run_command(["pdfinfo", "-f", "1", "-l", str(pages), str(path)]).stdout
    sizes = re.findall(r"^Page\s+\d+ size:\s+([\d.]+) x ([\d.]+) pts", info, re.MULTILINE)
    if len(sizes) != pages:
        raise RuntimeError(f"could not read all PDF page sizes for {path}")
    actual = []
    for page, (width, height) in enumerate(sizes, 1):
        width, height = float(width), float(height)
        short, long = sorted((width, height))
        if abs(short - a4_width) > tolerance or abs(long - a4_height) > tolerance:
            raise RuntimeError(f"{path} page {page} is not A4: {width} x {height} pt")
        orientation = WD_ORIENT.LANDSCAPE if width > height else WD_ORIENT.PORTRAIT
        if not actual or actual[-1] != orientation:
            actual.append(orientation)
    if actual != expected:
        raise RuntimeError(f"{path} page orientation does not match the Markdown")


def visible_question_entries(source_text: str) -> list[tuple[str, int | None, str]]:
    """Map IDs to visible numbers, respecting unnumbered material and prompts."""
    visible_number = 0
    number_questions = UNNUMBERED_QUESTIONS_MARKER not in source_text
    lines = source_text.splitlines()
    table_end = 0
    entries: list[tuple[str, int | None, str]] = []
    for index, raw_line in enumerate(lines):
        if index >= table_end:
            table = markdown_table(lines, index)
            matching_table = False
            if table is not None:
                _, table_end = table
                matching_table = (previous_nonempty_line(lines, index) or "").strip() == MATCHING_TABLE_MARKER
            elif CHINESE_SECTION_RE.match(re.sub(r"^#{1,6}\s+", "", raw_line.strip())):
                visible_number = 0
        for question in QUESTION_RE.finditer(raw_line):
            payload = question.group(2).strip()
            if not number_questions or matching_table or "<han>" in payload:
                entries.append((question.group(1), None, payload))
                continue
            visible_number += 1
            entries.append((question.group(1), visible_number, payload))
    return entries


def normalized_math_pdf_text(text: str) -> str:
    text = re.sub(r"\^(?:\{([^{}]+)\}|([0-9a-zA-Z]))", r"\1\2", text)
    text = re.sub(r"_(?:\{([^{}]+)\}|([0-9]))", r"\1\2", text)
    text = (
        text.replace("－", "-")
        .replace("−", "-")
        .replace("＋", "+")
        .replace("（", "(")
        .replace("）", ")")
        .replace("│", "|")
    )
    return normalized_pdf_text(text)


def check_duplex_source_pages(source_text: str, page_texts: list[str]) -> None:
    """Keep each explicitly labelled original page on one front/back sheet."""
    faces = list(SOURCE_FACE_RE.finditer(source_text))
    if not faces:
        return
    expected = [(int(m[1]), m[2]) for m in faces]
    paired = [
        (page, side)
        for page in range(expected[0][0], expected[-1][0] + 1)
        for side in ("正面", "背面")
    ]
    if expected != paired:
        raise RuntimeError("duplex source pages must be consecutive front/back pairs")
    if len(page_texts) != len(faces):
        raise RuntimeError(f"duplex source pages require exactly {len(faces)} PDF pages; got {len(page_texts)}")
    questions = {key: (number, prompt) for key, number, prompt in visible_question_entries(source_text)}
    for index, (face, page_text) in enumerate(zip(faces, page_texts)):
        actual = [(int(m[1]), m[2]) for m in SOURCE_FACE_RE.finditer(page_text)]
        if actual != [expected[index]]:
            raise RuntimeError(f"duplex PDF page {index + 1} has wrong or mixed source page labels: {actual}")
        end = faces[index + 1].start() if index + 1 < len(faces) else len(source_text)
        content = source_text[face.end() : end]
        normalized = normalized_pdf_text(page_text)
        for question in QUESTION_RE.finditer(content):
            number, prompt = questions[question[1]]
            prompt = re.sub(r"</?han>", "", prompt)
            question_text = normalized_pdf_text(f"{number}. {prompt}" if number is not None else prompt)
            if question_text not in normalized:
                raise RuntimeError(f"duplex PDF page {index + 1} is missing its question {question[1]}")
            # Unnumbered writing words follow the reading material. Remove their
            # last occurrence so a substring such as 美丽 does not erase 美丽的.
            normalized = (
                "".join(normalized.rsplit(question_text, 1))
                if number is None
                else normalized.replace(question_text, "", 1)
            )
        terms = [part for m in PINYIN_RE.finditer(content) for part in (m[2], m[3])]
        terms.extend(re.findall(r"<phonetics>([^<>]+)</phonetics>", content))
        for term in terms:
            if normalized_pdf_text(term) not in normalized:
                raise RuntimeError(f"duplex PDF page {index + 1} is missing its annotated or phonetic item: {term}")


def check_pdf(
    path: Path,
    expected_title: str,
    source_text: str,
    max_pages: int | None,
    *,
    ignored_terms: Iterable[str] = (),
    a4_points: tuple[float, float] = DEFAULT_A4_POINTS,
    tolerance: float = DEFAULT_A4_TOLERANCE,
    odd_page_exempt_markers: Iterable[str] = DEFAULT_ODD_PAGE_EXEMPT_MARKERS,
) -> list[str]:
    messages: list[str] = []
    path = require_file(path)
    pages, _, _ = pdfinfo(path)
    if pages < 1:
        raise RuntimeError(f"{path} has {pages} page(s), expected at least 1")
    if max_pages is not None and pages > max_pages:
        raise RuntimeError(f"{path} has {pages} page(s), expected 1-{max_pages}")
    if pages % 2 == 1 and not any(marker in source_text for marker in odd_page_exempt_markers):
        messages.append(
            f"PDF has odd page count {pages}; duplex printing prefers even pages"
        )

    text = pdf_text(path)
    if expected_title not in text:
        raise RuntimeError(f"{path} is missing the Markdown title")
    check_pdf_page_layout(path, pages, source_text, a4_points=a4_points, tolerance=tolerance)
    if INTERNAL_ID_RE.search(text):
        raise RuntimeError(f"{path} exposes internal question ids in the child PDF")
    visible_entries = visible_question_entries(source_text)
    normalized = normalized_pdf_text(text)
    raw_normalized = normalized_pdf_text(run_command(["pdftotext", "-raw", str(path), "-"]).stdout)
    math_raw_normalized = normalized_math_pdf_text(raw_normalized)
    missing_questions = []
    visible_prompts = []
    for identifier, number, payload in visible_entries:
        # Poppler's raw order for native Word ruby is syllable, then Han
        # character. Keep both so annotated question text is checked in full.
        payload = PINYIN_RE.sub(
            lambda match: "".join(
                syllable + char for char, syllable in zip(match[2], match[3].split())
            )
            if match[1] == "ruby"
            else match[3] + "（" + match[2] + "）",
            payload,
        )
        rendered_payload = re.sub(r"(?:\*\*|`|〔|〕|</?(?:han|phonetics)>)", "", payload).replace(r"\|", "|")
        fraction = FRACTION_RE.search(rendered_payload)
        # PDF text extractors linearize native stacked fractions inconsistently:
        # numerators may be emitted before the question line and denominators
        # after it. Anchor such questions through the stable text before the
        # first fraction while still checking their visible per-section number.
        stable_payload = rendered_payload[: fraction.start()] if fraction else rendered_payload
        visible_text = f"{number}. {stable_payload}" if number is not None else stable_payload
        expected = normalized_pdf_text(visible_text)
        math_expected = normalized_math_pdf_text(visible_text)
        if stable_payload.strip():
            visible_prompts.append(expected)
        if expected not in normalized and expected not in raw_normalized and math_expected not in math_raw_normalized:
            missing_questions.append(identifier)
    if missing_questions:
        raise RuntimeError(f"{path} is missing visible rendered questions: {missing_questions}")
    page_texts = pdf_page_bodies(text, path.name, pages)
    strip_list = [normalized_pdf_text(term) for term in ignored_terms if normalized_pdf_text(term)]
    normalized_title = normalized_pdf_text(expected_title)
    image_pdf = None
    for page, body in enumerate(page_texts, start=1):
        body = body.replace(normalized_title, "")
        for term in strip_list:
            body = body.replace(term, "")
        # A one-question dictation sheet may have very little text and ample writing space.
        if len(body) >= 20 or any(prompt in body for prompt in visible_prompts):
            continue
        if "![" in source_text:
            if image_pdf is None:
                from pypdf import PdfReader

                image_pdf = PdfReader(path)
            if image_pdf.pages[page - 1].images:
                continue
        raise RuntimeError(f"{path} page {page} is blank or nearly blank")
    check_duplex_source_pages(source_text, page_texts)
    page_limit = "no page limit" if max_pages is None else f"max {max_pages} page(s)"
    messages.append(f"PDF OK: {path} ({pages} A4 page(s), {page_limit}, no blank pages)")
    return messages


def main() -> None:
    args = parse_args()
    source = require_file(args.source_md)
    answer = require_file(args.answer_md)
    source_text = source.read_text(encoding="utf-8")
    title = markdown_title(source_text, "child Markdown")
    messages = check_markdown_pair(
        source, answer, args.material_type, content_type=args.content_type, reference_only=args.reference_only
    )
    messages.extend(check_docx(args.docx, title))
    messages.extend(
        check_pdf(
            args.pdf,
            title,
            source_text,
            args.max_pages,
            ignored_terms=args.ignore_term,
            odd_page_exempt_markers=(
                DEFAULT_ODD_PAGE_EXEMPT_MARKERS
                if args.odd_page_exempt_markers is None
                else args.odd_page_exempt_markers
            ),
        )
    )
    for message in messages:
        print(message)


if __name__ == "__main__":
    main()
