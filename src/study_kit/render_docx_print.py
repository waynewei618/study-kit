#!/usr/bin/env python3
"""Render print-material Markdown to DOCX.

The Markdown remains the source of truth. This helper applies the fixed
DOCX layout documented in docs/docx_print_layout.md: A4, Songti, 10.5 pt,
1.2 line spacing, compact paragraphs, and native Word tables.
"""

from __future__ import annotations

import argparse
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.section import Section
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph

from .fonts import RARE_HAN_FONT_FAMILY
from .print_validation_common import QUESTION_MARKER_RE, markdown_title


PINYIN_RE = re.compile(r"<(ruby|pinyin)>([^<>]+)<rt>([^<>]+)</rt></\1>")
INLINE_RE = re.compile(
    r"(<(?:ruby|pinyin)>[^<>]+<rt>[^<>]+</rt></(?:ruby|pinyin)>"
    r"|<phonetics>[^<>]+</phonetics>"
    r"|<han>[\u3400-\u9fff]+</han>"
    r"|\*\*[^*]+\*\*|`[^`]+`|〔[^〔〕]+〕)"
)
_EXP_PART = r"(?:\^(?:\{([^{}]+)\}|([0-9a-zA-Z]))|_(?:\{([^{}]+)\}|([0-9])))"
ATOMIC_EXP_RE = re.compile(rf"((?<![0-9])[0-9]+|[a-zA-Zα-ωΑ-Ω]|[)）]){_EXP_PART}")
MATH_EXP_TOKEN_RE = re.compile(
    rf"(?:\([^()\n]+\)|（[^（）\n]+）){_EXP_PART}"
    rf"|[0-9a-zA-Zα-ωΑ-Ω]*(?:(?<![0-9])[0-9]+|[a-zA-Zα-ωΑ-Ω]|[)）]){_EXP_PART}"
    rf"(?:[0-9a-zA-Zα-ωΑ-Ω]+(?:{_EXP_PART})?|{_EXP_PART})*"
)
_FRACTION_TERM = r"(?:[0-9a-zA-Zα-ωΑ-Ω²³]+(?:\^(?:\{[^{}]+\}|[0-9a-zA-Z])[0-9a-zA-Zα-ωΑ-Ω²³]*)*|\([0-9a-zA-Zα-ωΑ-Ω²³^+{}\-－＋\s]+\))"
FRACTION_RE = re.compile(
    rf"(?<![0-9a-zA-Z_²³/^{{}}])({_FRACTION_TERM})/({_FRACTION_TERM})(?![0-9a-zA-Z_²³/^{{}}])"
)
BOLD_ONLY_RE = re.compile(r"^\*\*[^*]+\*\*$")
ORDERED_RE = re.compile(r"^\d+\.\s+")
MATCHING_TABLE_MARKER = "<!-- matching-table -->"
UNNUMBERED_QUESTIONS_MARKER = "<!-- unnumbered-questions -->"
STUDY_BLOCKS_MARKER = "<!-- study-blocks -->"
PAGE_ORIENTATIONS = {
    "<!-- page-orientation: landscape -->": WD_ORIENT.LANDSCAPE,
    "<!-- page-orientation: portrait -->": WD_ORIENT.PORTRAIT,
}
ANSWER_SPACE_RE = re.compile(r"^<!--\s*answer-space:\s*([1-4]|oral)\s*-->$")
MATERIAL_TIER_RE = re.compile(r"^<!--\s*material-tier:\s*([^<>\n]+?)\s*-->$", re.MULTILINE)
TABLE_SEPARATOR_RE = re.compile(r"^\s*\|\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|\s*$")
CIRCLED_OPTION_RE = re.compile(r"^[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳]")
LETTERED_OPTION_RE = re.compile(r"^[A-Z][.、]\s+")
CHINESE_SECTION_RE = re.compile(r"^[一二三四五六七八九十]、")
SCIENCE_FRAME_RE = re.compile(r"^(?:现象|证据|结论|原因|应用)[:：]")
IMAGE_RE = re.compile(r"^!\[[^\]]*\]\(([^)]+)\)(?:\{width=([\d.]+)cm\})?$")
VOCAB_GROUP_HEADING_RE = re.compile(r"^[A-D][.、]\s+")
VOCAB_SELF_TEST_HEADING = "词汇自测"
SOURCE_INDENT_CM = 0.42
OPTION_INDENT_CM = 0.84
SHORT_INTRO_MAX_CHARS = 80
RARE_HAN_FONT = RARE_HAN_FONT_FAMILY
RARE_HAN_GLYPHS = {"𮉫"}
SPECIAL_FONT_RE = re.compile(r"(/[a-zɐ-ʯˈˌːˑθðŋæɡ() .-]+/|" + "|".join(map(re.escape, RARE_HAN_GLYPHS)) + ")")

STYLE_PROFILES = {
    "standard": {
        "title_size": 16,
        "title_after": 6,
        "h2_size": 12,
        "h2_before": 4,
        "h2_after": 2,
        "h3_size": 10.8,
        "h3_before": 3,
        "h3_after": 1,
        "checkbox_indent": 0.42,
        "bullet_indent": 0.42,
        "ordered_indent": 0.42,
        "body_after": 0,
    },
    "english": {
        "title_size": 15,
        "title_after": 4,
        "h2_size": 11.5,
        "h2_before": 2,
        "h2_after": 0,
        "h3_size": 10.8,
        "h3_before": 3,
        "h3_after": 1,
        "checkbox_indent": 0.35,
        "bullet_indent": 0.35,
        "ordered_indent": None,
        "body_after": 0,
    },
}


@dataclass(frozen=True)
class DocxFontConfig:
    """Normal style font and body size shared by rendering and validation."""

    name: str = "宋体"
    size_pt: float = 10.5

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("DOCX font name must not be empty")
        if self.size_pt <= 0 or self.size_pt % 0.5:
            raise ValueError("DOCX font size must be a positive multiple of 0.5 pt")


DEFAULT_DOCX_FONT = DocxFontConfig()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render Markdown print material to DOCX.")
    parser.add_argument(
        "--profile",
        choices=sorted(STYLE_PROFILES),
        default="standard",
        help="Layout profile. Use 'english' for compact English grammar daily practice.",
    )
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    return parser.parse_args()


def set_run_font(run, size_pt: float = 10.5, bold: bool = False, font: str = "宋体") -> None:
    run.bold = bold
    run.font.size = Pt(size_pt)
    run.font.name = font
    run._element.rPr.rFonts.set(qn("w:eastAsia"), font)


def _add_plain_text_runs(
    paragraph,
    text: str,
    *,
    size_pt: float,
    bold: bool,
    font: str = "宋体",
    east_asia_font: str | None = None,
) -> None:
    """Keep IPA in one font, and render textbook-only rare Han glyphs explicitly."""
    for part in SPECIAL_FONT_RE.split(text):
        if not part:
            continue
        selected_font = RARE_HAN_FONT if part in RARE_HAN_GLYPHS else (
            "DejaVu Sans" if SPECIAL_FONT_RE.fullmatch(part) else font
        )
        run = paragraph.add_run(part)
        set_run_font(run, size_pt=size_pt, bold=bold, font=selected_font)
        if part not in RARE_HAN_GLYPHS and east_asia_font is not None:
            run._element.rPr.rFonts.set(qn("w:eastAsia"), east_asia_font)


def add_text_runs(
    paragraph,
    text: str,
    *,
    size_pt: float,
    bold: bool,
    font: str = "宋体",
    east_asia_font: str | None = None,
) -> None:
    """Render LaTeX exponent/subscript tokens as native OMML and plain text runs."""
    if "^" not in text and "_" not in text:
        _add_plain_text_runs(
            paragraph, text, size_pt=size_pt, bold=bold, font=font, east_asia_font=east_asia_font
        )
        return
    position = 0
    for match in MATH_EXP_TOKEN_RE.finditer(text):
        if match.start() > position:
            _add_plain_text_runs(
                paragraph,
                text[position : match.start()],
                size_pt=size_pt,
                bold=bold,
                font=font,
                east_asia_font=east_asia_font,
            )
        add_omml_power(paragraph, match.group(0), size_pt=size_pt, bold=bold)
        position = match.end()
    if position < len(text):
        _add_plain_text_runs(
            paragraph,
            text[position:],
            size_pt=size_pt,
            bold=bold,
            font=font,
            east_asia_font=east_asia_font,
        )


def set_paragraph_base(paragraph, *, before: float = 0, after: float = 0, line_spacing: float = 1.2) -> None:
    fmt = paragraph.paragraph_format
    fmt.space_before = Pt(before)
    fmt.space_after = Pt(after)
    fmt.line_spacing = line_spacing


def next_nonempty_line(lines: list[str], index: int) -> str | None:
    for candidate in lines[index + 1 :]:
        if candidate.strip():
            return candidate
    return None


def previous_nonempty_line(lines: list[str], index: int) -> str | None:
    for candidate in reversed(lines[:index]):
        if candidate.strip():
            return candidate
    return None


def next_line_is_answer_or_option(raw_line: str | None) -> bool:
    if raw_line is None:
        return False
    stripped = raw_line.strip()
    if not stripped:
        return False
    if QUESTION_MARKER_RE.match(stripped):
        return False
    if ANSWER_SPACE_RE.fullmatch(stripped):
        return True
    if IMAGE_RE.match(stripped):
        return True
    if "___" in stripped:
        return True
    return raw_line.startswith("  ") or bool(
        re.match(
            r"^(?:答|正确句|改|经度|纬度|形状|指示|向|现象|证据|结论|原因|应用|"
            r"第[一二三四五六七八九十]步)[:：]",
            stripped,
        )
    )


def set_paragraph_shading(paragraph, fill: str) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:fill"), fill)
    spacing = p_pr.find(qn("w:spacing"))
    if spacing is None:
        p_pr.append(shd)
    else:
        p_pr.insert(p_pr.index(spacing), shd)


def configure_document(doc: Document, filename: str, *, font: DocxFontConfig = DEFAULT_DOCX_FONT) -> None:
    zoom = doc.settings.element.find(qn("w:zoom"))
    if zoom is not None:
        zoom.set(qn("w:percent"), "100")

    section = doc.sections[0]
    section.page_width = Cm(21)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(1.7)
    section.right_margin = Cm(1.7)
    section.bottom_margin = Cm(1.5)
    section.left_margin = Cm(1.7)
    section.header_distance = Cm(1.27)
    section.footer_distance = Cm(1.27)

    style = doc.styles["Normal"]
    style.font.name = font.name
    style.font.size = Pt(font.size_pt)
    style._element.rPr.rFonts.set(qn("w:eastAsia"), font.name)
    style.paragraph_format.line_spacing = 1.2
    style.paragraph_format.space_before = Pt(0)
    style.paragraph_format.space_after = Pt(0)

    footer = section.footer
    paragraph = footer.paragraphs[0] if footer.paragraphs else footer.add_paragraph()
    paragraph.text = ""
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_paragraph_base(paragraph)
    size = 8
    run = paragraph.add_run(f"{filename} | 第 ")
    set_run_font(run, size_pt=size)
    for field, following in (("PAGE", " 页 / 共 "), ("NUMPAGES", " 页")):
        begin = OxmlElement("w:fldChar")
        begin.set(qn("w:fldCharType"), "begin")
        paragraph.add_run()._r.append(begin)
        instruction = OxmlElement("w:instrText")
        instruction.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        instruction.text = f" {field} "
        paragraph.add_run()._r.append(instruction)
        separate = OxmlElement("w:fldChar")
        separate.set(qn("w:fldCharType"), "separate")
        paragraph.add_run()._r.append(separate)
        value = paragraph.add_run("1")
        set_run_font(value, size_pt=size)
        end = OxmlElement("w:fldChar")
        end.set(qn("w:fldCharType"), "end")
        paragraph.add_run()._r.append(end)
        run = paragraph.add_run(following)
        set_run_font(run, size_pt=size)


def add_inline_runs(paragraph, text: str, *, size_pt: float | None = None, default_bold: bool = False) -> None:
    normal_font = paragraph.part.document.styles["Normal"].font
    font_name = normal_font.name or DEFAULT_DOCX_FONT.name
    if size_pt is None:
        size_pt = normal_font.size.pt if normal_font.size is not None else DEFAULT_DOCX_FONT.size_pt
    pos = 0
    for match in INLINE_RE.finditer(text):
        if match.start() > pos:
            add_text_runs(
                paragraph,
                text[pos : match.start()],
                size_pt=size_pt,
                bold=default_bold,
                font=font_name,
            )
        token = match.group(0)
        if token.startswith(("<ruby>", "<pinyin>")):
            add_pinyin_runs(paragraph, token, font=font_name)
        elif token.startswith("<phonetics>"):
            add_text_runs(paragraph, token[11:-12], size_pt=16, bold=False, font="DejaVu Sans")
        elif token.startswith("<han>"):
            add_text_runs(paragraph, token[5:-6], size_pt=16, bold=False, font=font_name)
        elif token.startswith("**"):
            add_text_runs(paragraph, token[2:-2], size_pt=size_pt, bold=True, font=font_name)
        elif token.startswith("`"):
            add_math_runs(paragraph, token[1:-1], size_pt=size_pt, bold=default_bold, east_asia_font=font_name)
        elif token.startswith("〔"):
            run_count = len(paragraph.runs)
            add_text_runs(paragraph, token[1:-1], size_pt=size_pt, bold=default_bold, font=font_name)
            for run in paragraph.runs[run_count:]:
                run.underline = True
        pos = match.end()
    if pos < len(text):
        add_text_runs(paragraph, text[pos:], size_pt=size_pt, bold=default_bold, font=font_name)


def add_pinyin_runs(paragraph, token: str, *, font: str = DEFAULT_DOCX_FONT.name) -> None:
    """Render an explicitly checked Han/syllable pair; never infer readings."""
    match = PINYIN_RE.fullmatch(token)
    if match is None:
        raise ValueError(f"invalid pinyin markup: {token}")
    mode, han, spelling = match.groups()
    syllables = spelling.split()
    if len(han) != len(syllables) or not all("\u3400" <= c <= "\u9fff" for c in han):
        raise ValueError(f"pinyin must have one syllable per Han character: {token}")
    paragraph.paragraph_format.keep_together = True
    if mode == "pinyin":
        add_text_runs(
            paragraph,
            "\u2060".join(spelling.replace(" ", "\u00a0")),
            size_pt=12,
            bold=False,
            font="DejaVu Sans",
        )
        add_text_runs(
            paragraph,
            "\u2060（" + "\u2060".join(han) + "）\u2060",
            size_pt=16,
            bold=False,
            font=font,
        )
        return
    for index, (char, syllable) in enumerate(zip(han, syllables)):
        if index:
            paragraph.add_run("\u2060")
        ruby = OxmlElement("w:ruby")
        properties = OxmlElement("w:rubyPr")
        for key, value in (
            ("rubyAlign", "center"),
            ("hps", "24"),
            ("hpsRaise", "34"),
            ("hpsBaseText", "32"),
            ("lid", "zh-CN"),
        ):
            element = OxmlElement(f"w:{key}")
            element.set(qn("w:val"), value)
            properties.append(element)
        ruby.append(properties)
        for name, value, size, run_font in (
            ("rt", "\u2009" + syllable + "\u2009", 12, "DejaVu Sans"),
            ("rubyBase", char, 16, font),
        ):
            content = OxmlElement(f"w:{name}")
            run = paragraph.add_run(value)
            set_run_font(run, size_pt=size, font=run_font)
            content.append(run._r)
            ruby.append(content)
        paragraph.add_run()._r.append(ruby)


def _make_omml_run(text: str, *, size_pt: float, bold: bool = False) -> OxmlElement:
    norm = (
        text.replace("－", "−")
        .replace("-", "−")
        .replace("＋", "+")
        .replace("（", "(")
        .replace("）", ")")
        .replace("|", "│")
    )
    math_run = OxmlElement("m:r")
    run_properties = OxmlElement("w:rPr")
    fonts = OxmlElement("w:rFonts")
    fonts.set(qn("w:ascii"), "Cambria Math")
    fonts.set(qn("w:hAnsi"), "Cambria Math")
    fonts.set(qn("w:eastAsia"), "宋体")
    run_properties.append(fonts)
    if bold:
        run_properties.append(OxmlElement("w:b"))
    size = OxmlElement("w:sz")
    size.set(qn("w:val"), str(round(size_pt * 2)))
    run_properties.append(size)
    math_run.append(run_properties)
    math_text = OxmlElement("m:t")
    math_text.text = norm
    math_run.append(math_text)
    return math_run


def _populate_omml_container(container, text: str, *, size_pt: float, bold: bool = False) -> None:
    position = 0
    for match in ATOMIC_EXP_RE.finditer(text):
        if match.start() > position:
            container.append(_make_omml_run(text[position : match.start()], size_pt=size_pt, bold=bold))
        base_str = match.group(1)
        sup_str = match.group(2) if match.group(2) is not None else match.group(3)
        sub_str = match.group(4) if match.group(4) is not None else match.group(5)
        if sup_str is not None:
            script_el = OxmlElement("m:sSup")
            base_el = OxmlElement("m:e")
            base_el.append(_make_omml_run(base_str, size_pt=size_pt, bold=bold))
            val_el = OxmlElement("m:sup")
            val_el.append(_make_omml_run(sup_str, size_pt=size_pt, bold=bold))
        else:
            script_el = OxmlElement("m:sSub")
            base_el = OxmlElement("m:e")
            base_el.append(_make_omml_run(base_str, size_pt=size_pt, bold=bold))
            val_el = OxmlElement("m:sub")
            val_el.append(_make_omml_run(sub_str, size_pt=size_pt, bold=bold))
        script_el.append(base_el)
        script_el.append(val_el)
        container.append(script_el)
        position = match.end()
    if position < len(text):
        container.append(_make_omml_run(text[position:], size_pt=size_pt, bold=bold))


def add_omml_power(paragraph, text: str, *, size_pt: float, bold: bool = False) -> None:
    """Append a native Word OMML power/monomial expression that survives PDF conversion."""
    math = OxmlElement("m:oMath")
    _populate_omml_container(math, text, size_pt=size_pt, bold=bold)
    paragraph._p.append(math)


def add_omml_fraction(paragraph, numerator: str, denominator: str, *, size_pt: float, bold: bool = False) -> None:
    """Append a native Word stacked fraction that survives PDF conversion."""
    math = OxmlElement("m:oMath")
    fraction = OxmlElement("m:f")
    fraction_properties = OxmlElement("m:fPr")
    fraction_type = OxmlElement("m:type")
    fraction_type.set(qn("w:val"), "bar")
    fraction_properties.append(fraction_type)
    fraction.append(fraction_properties)

    for tag, value in (("m:num", numerator), ("m:den", denominator)):
        if value.startswith("(") and value.endswith(")") and "(" not in value[1:-1]:
            value = value[1:-1]
        container = OxmlElement(tag)
        _populate_omml_container(container, value, size_pt=size_pt, bold=bold)
        fraction.append(container)

    math.append(fraction)
    paragraph._p.append(math)


def add_math_runs(
    paragraph, text: str, *, size_pt: float, bold: bool, east_asia_font: str = DEFAULT_DOCX_FONT.name
) -> None:
    """Render numeric or algebraic a/b tokens in inline-code math as stacked fractions."""
    # 一整段行内分数可以含小数、相乘的括号因子，例如 `((x-y)(x+y))/(1.5x)`。
    pair = re.fullmatch(r"\(([^/]+)\)/\(([^/]+)\)", text)
    if pair and not FRACTION_RE.fullmatch(text):
        add_omml_fraction(paragraph, pair[1], pair[2], size_pt=size_pt, bold=bold)
        return
    position = 0
    for match in FRACTION_RE.finditer(text):
        if match.start() > position:
            add_text_runs(
                paragraph,
                text[position : match.start()],
                size_pt=size_pt,
                bold=bold,
                font="Arial",
                east_asia_font=east_asia_font,
            )
        add_omml_fraction(paragraph, match.group(1), match.group(2), size_pt=size_pt)
        position = match.end()
    if position < len(text):
        add_text_runs(
            paragraph,
            text[position:],
            size_pt=size_pt,
            bold=bold,
            font="Arial",
            east_asia_font=east_asia_font,
        )


def add_paragraph(
    doc: Document,
    text: str = "",
    *,
    size_pt: float | None = None,
    bold: bool = False,
    align=None,
    before: float = 0,
    after: float = 0,
    line_spacing: float = 1.2,
    indent_left_cm: float | None = None,
    indent_first_line: bool = False,
    shade: str | None = None,
    keep_with_next: bool = False,
) -> Paragraph:
    paragraph = doc.add_paragraph()
    if align is not None:
        paragraph.alignment = align
    set_paragraph_base(paragraph, before=before, after=after, line_spacing=line_spacing)
    if indent_left_cm is not None:
        paragraph.paragraph_format.left_indent = Cm(indent_left_cm)
    if indent_first_line:
        normal_size = doc.styles["Normal"].font.size or Pt(DEFAULT_DOCX_FONT.size_pt)
        paragraph.paragraph_format.first_line_indent = 2 * (normal_size if size_pt is None else Pt(size_pt))
    paragraph.paragraph_format.keep_with_next = keep_with_next
    if shade is not None:
        set_paragraph_shading(paragraph, shade)
    add_inline_runs(paragraph, text, size_pt=size_pt, default_bold=bold)
    return paragraph


def add_page_break(doc: Document) -> None:
    paragraph = doc.add_paragraph()
    set_paragraph_base(paragraph)
    paragraph.paragraph_format.page_break_before = True
    paragraph.paragraph_format.keep_with_next = True
    paragraph.paragraph_format.line_spacing = Pt(1)


def add_answer_space(doc: Document, line_count: int) -> None:
    """Add invisible, borderless handwriting space to the printed document."""
    for index in range(line_count):
        paragraph = doc.add_paragraph()
        set_paragraph_base(paragraph, line_spacing=1.2)
        paragraph.paragraph_format.keep_with_next = index < line_count - 1
        add_inline_runs(paragraph, "\u00a0")


def table_cells(line: str) -> list[str]:
    return [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", line.strip()[1:-1])]


def markdown_table(lines: list[str], index: int) -> tuple[list[list[str]], int] | None:
    """Read a pipe table, retaining cell breaks and handwriting directives."""
    if index + 1 >= len(lines) or not TABLE_SEPARATOR_RE.fullmatch(lines[index + 1]):
        return None
    if not lines[index].strip().startswith("|") or not lines[index].strip().endswith("|"):
        raise RuntimeError("Markdown table requires a header with outer pipes")
    rows = [table_cells(lines[index])]
    columns = len(rows[0])
    if len(table_cells(lines[index + 1])) != columns:
        raise RuntimeError("Markdown table header and separator have different column counts")
    end = index + 2
    while end < len(lines) and lines[end].strip().startswith("|"):
        if not lines[end].strip().endswith("|"):
            raise RuntimeError("Markdown table row requires a closing pipe")
        cells = table_cells(lines[end])
        if len(cells) != columns:
            raise RuntimeError("Markdown table rows have different column counts")
        rows.append(cells)
        end += 1
    if len(rows) < 2:
        raise RuntimeError("Markdown table requires at least one data row")
    return rows, end


def add_markdown_table(
    doc: Document,
    rows: list[list[str]],
    visible_number: int,
    *,
    matching: bool = False,
    number_questions: bool = True,
) -> int:
    """Use fixed page-width columns, repeated headers and unsplit data rows."""
    if len(doc.element.body) > 1 and doc.element.body[-2].tag == qn("w:tbl"):
        # Writer otherwise merges adjacent tables, including unrelated headers.
        separator = doc.add_paragraph()
        set_paragraph_base(separator)
        separator.paragraph_format.line_spacing = Pt(2)
        separator.paragraph_format.keep_with_next = True
    pinyin_table = any(PINYIN_RE.search(value) or "<han>" in value for row in rows for value in row)
    columns = len(rows[0])
    weights = []
    for column in range(columns):
        lengths = [
            len(re.sub(r"<!--.*?-->|\[Q\d+\]|\*\*", "", part))
            for row in rows
            for part in re.split(r"<br\s*/?>", row[column])
        ]
        weights.append(1 if pinyin_table else max(8, min(64, max(lengths))) ** 0.5)
    section = doc.sections[-1]
    width = section.page_width.twips - section.left_margin.twips - section.right_margin.twips
    widths = [round(width * weight / sum(weights)) for weight in weights]
    widths[-1] = width - sum(widths[:-1])
    table = doc.add_table(rows=0, cols=columns)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    properties = table._tbl.tblPr
    properties.find(qn("w:tblW")).set(qn("w:w"), str(width))
    properties.find(qn("w:tblW")).set(qn("w:type"), "dxa")
    margins = OxmlElement("w:tblCellMar")
    for edge, value in (("top", 35), ("bottom", 35), ("left", 70), ("right", 70)):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:w"), str(value))
        element.set(qn("w:type"), "dxa")
        margins.append(element)
    properties.append(margins)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "nil" if matching else "single")
        element.set(qn("w:sz"), "4")
        element.set(qn("w:color"), "B7B7B7")
        borders.append(element)
    properties.append(borders)
    for column, twips in zip(table.columns, widths):
        column.width = Pt(twips / 20)
    for row_index, values in enumerate(rows):
        if row_index == 0 and not any(values):
            continue
        row = table.add_row()
        row_properties = row._tr.get_or_add_trPr()
        row_properties.append(OxmlElement("w:cantSplit"))
        if row_index == (0 if any(rows[0]) else 1):
            header = OxmlElement("w:tblHeader")
            header.set(qn("w:val"), "1" if any(rows[0]) else "0")
            row_properties.append(header)
        for cell, value, twips in zip(row.cells, values, widths):
            cell.width = Pt(twips / 20)
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.TOP
            if row_index == 0:
                shading = OxmlElement("w:shd")
                shading.set(qn("w:fill"), "EEEEEE")
                cell._tc.get_or_add_tcPr().append(shading)
            for part_index, part in enumerate(re.split(r"<br\s*/?>", value)):
                part = part.strip()
                space = ANSWER_SPACE_RE.fullmatch(part)
                if space:
                    if space.group(1).isdigit():
                        add_answer_space(cell, int(space.group(1)))
                        if part_index == 0:
                            cell._tc.remove(cell.paragraphs[0]._p)
                            if "<han>" in value:
                                for paragraph in cell.paragraphs:
                                    paragraph.paragraph_format.line_spacing = Pt(24)
                    continue
                paragraph = cell.paragraphs[0] if part_index == 0 else cell.add_paragraph()
                is_dense_matching = matching and not pinyin_table and not any("\t○" in val for r in rows for val in r)
                padding = (1 if columns >= 4 else 3) if pinyin_table else (2.5 if is_dense_matching else 0)
                set_paragraph_base(
                    paragraph,
                    before=padding,
                    after=padding,
                    line_spacing=1.18 if is_dense_matching else (1.0 if pinyin_table and columns >= 4 else 1.2),
                )
                if matching:
                    paragraph.paragraph_format.tab_stops.add_tab_stop(Cm(2.0))
                paragraph.paragraph_format.keep_with_next = row_index < len(rows) - 1 if pinyin_table else row_index == 0
                question = QUESTION_MARKER_RE.match(part)
                if question:
                    part = question.group(2)
                    if number_questions and not matching and "<han>" not in part:
                        visible_number += 1
                        part = f"{visible_number}. {part}"
                add_inline_runs(paragraph, part, default_bold=row_index == 0)
    return visible_number


def render_markdown(
    source: Path, output: Path, *, profile_name: str = "standard", font: DocxFontConfig | None = None
) -> str:
    if profile_name not in STYLE_PROFILES and font is None:
        raise ValueError(f"unknown style profile: {profile_name}")
    font = font or DEFAULT_DOCX_FONT
    text = source.read_text(encoding="utf-8")
    study_blocks = STUDY_BLOCKS_MARKER in text.splitlines()
    profile = STYLE_PROFILES.get(profile_name, STYLE_PROFILES["standard"]).copy()
    if study_blocks:
        profile.update(
            title_size=16,
            title_after=8,
            h2_size=14,
            h2_before=6,
            h2_after=8,
            h3_size=11.5,
            h3_before=12,
            h3_after=6,
            body_after=3,
        )
    number_questions = UNNUMBERED_QUESTIONS_MARKER not in text
    remaining_markup = PINYIN_RE.sub("", text)
    remaining_markup = re.sub(r"<han>[\u3400-\u9fff]+</han>", "", remaining_markup)
    if re.search(r"</?(?:ruby|pinyin|rt|han)\b", remaining_markup):
        raise ValueError("malformed pinyin or Han markup in Markdown")
    lines = text.splitlines()
    title = markdown_title(text, "child Markdown")

    doc = Document()
    configure_document(doc, f"{output.stem}.pdf", font=font)
    heading_size_offset = font.size_pt - DEFAULT_DOCX_FONT.size_pt

    visible_question_number = 0
    table_end = 0
    keep_start: int | None = None

    for index, raw_line in enumerate(lines):
        if index < table_end:
            continue
        table = markdown_table(lines, index)
        if table is not None:
            rows, table_end = table
            matching = (previous_nonempty_line(lines, index) or "").strip() == MATCHING_TABLE_MARKER
            visible_question_number = add_markdown_table(
                doc, rows, visible_question_number, matching=matching, number_questions=number_questions
            )
            continue
        if raw_line.strip().startswith("|"):
            raise RuntimeError("Markdown table row is missing its header and separator")
        line = raw_line.rstrip()
        stripped = line.strip()
        visible_section_text = re.sub(r"^#{1,6}\s+", "", stripped)
        previous_raw = previous_nonempty_line(lines, index)
        previous_stripped = previous_raw.strip() if previous_raw is not None else ""
        next_raw = next_nonempty_line(lines, index)
        next_stripped = next_raw.strip() if next_raw is not None else ""
        if line.startswith("  ") and LETTERED_OPTION_RE.match(stripped):
            source_indent = OPTION_INDENT_CM
        elif line.startswith("  ") or CIRCLED_OPTION_RE.match(stripped):
            source_indent = SOURCE_INDENT_CM
        else:
            source_indent = None

        if not stripped:
            continue
        if stripped in PAGE_ORIENTATIONS:
            orientation = PAGE_ORIENTATIONS[stripped]
            section = doc.sections[-1]
            if section.orientation != orientation:
                if len(doc.element.body) > 1:
                    section = doc.add_section()
                section.page_width, section.page_height = section.page_height, section.page_width
                section.orientation = orientation
            continue
        if MATERIAL_TIER_RE.fullmatch(stripped) or stripped in (
            UNNUMBERED_QUESTIONS_MARKER,
            STUDY_BLOCKS_MARKER,
            MATCHING_TABLE_MARKER,
        ):
            continue
        if stripped == "<!-- keep-together:start -->":
            if keep_start is not None:
                raise ValueError("keep-together blocks must not be nested")
            keep_start = len(doc.element.body) - 1
            continue
        if stripped == "<!-- keep-together:end -->":
            if keep_start is None:
                raise ValueError("keep-together end without start")
            paragraphs = [
                p
                for block in list(doc.element.body)[keep_start:-1]
                for p in block.iter(qn("w:p"))
            ]
            for paragraph_index, paragraph in enumerate(paragraphs):
                paragraph.get_or_add_pPr().get_or_add_keepNext().val = paragraph_index < len(paragraphs) - 1
            keep_start = None
            continue
        answer_space = ANSWER_SPACE_RE.fullmatch(stripped)
        if answer_space is not None:
            if answer_space.group(1) != "oral":
                add_answer_space(doc, int(answer_space.group(1)))
            continue
        if CHINESE_SECTION_RE.match(visible_section_text):
            visible_question_number = 0
        if stripped == "---":
            add_page_break(doc)
            continue
        image_match = IMAGE_RE.match(stripped)
        if image_match is not None:
            img_rel_or_abs, width_spec = image_match.groups()
            img_path = Path(img_rel_or_abs)
            if not img_path.is_absolute():
                img_path = (source.parent / img_path).resolve()
            if not img_path.exists():
                candidate = (source.parent.parent / img_rel_or_abs).resolve()
                if candidate.exists():
                    img_path = candidate
                else:
                    raise FileNotFoundError(f"image not found: {img_rel_or_abs}")
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            set_paragraph_base(p, before=3, after=3)
            width_cm = float(width_spec) if width_spec else 16.0
            run = p.add_run()
            run.add_picture(str(img_path), width=Cm(width_cm))
            continue
        if stripped.startswith("# "):
            add_paragraph(
                doc,
                stripped.removeprefix("# ").strip(),
                size_pt=profile["title_size"] + heading_size_offset,
                bold=True,
                align=WD_ALIGN_PARAGRAPH.CENTER,
                after=profile["title_after"],
                keep_with_next=True,
            )
            continue
        if stripped.startswith("## "):
            add_paragraph(
                doc,
                stripped.removeprefix("## ").strip(),
                size_pt=profile["h2_size"] + heading_size_offset,
                bold=True,
                before=profile["h2_before"],
                after=profile["h2_after"],
                shade="D9D9D9" if study_blocks else None,
                keep_with_next=True,
            )
            continue
        if stripped.startswith("### "):
            heading_text = stripped.removeprefix("### ").strip()
            if study_blocks:
                heading_shade = "EFEFEF"
            elif VOCAB_GROUP_HEADING_RE.match(heading_text):
                heading_shade = "EAF2F8"
            elif heading_text in (VOCAB_SELF_TEST_HEADING, "30 秒自测"):
                heading_shade = "FFF2CC"
            else:
                heading_shade = None
            paragraph = add_paragraph(
                doc,
                heading_text,
                size_pt=profile["h3_size"] + heading_size_offset,
                bold=True,
                before=profile["h3_before"],
                after=profile["h3_after"],
                shade=heading_shade,
                indent_left_cm=0.22 if study_blocks else None,
                keep_with_next=True,
            )
            if study_blocks:
                borders = OxmlElement("w:pBdr")
                left = OxmlElement("w:left")
                for name, value in (
                    ("val", "single"),
                    ("sz", "18"),
                    ("space", "5"),
                    ("color", "000000"),
                ):
                    left.set(qn(f"w:{name}"), value)
                borders.append(left)
                paragraph._p.get_or_add_pPr().append(borders)
            continue
        question = QUESTION_MARKER_RE.match(stripped)
        if question is not None:
            prompt = question.group(2).strip()
            if number_questions and "<han>" not in prompt:
                visible_question_number += 1
                prompt = f"{visible_question_number}. {prompt}"
            add_paragraph(
                doc,
                prompt,
                indent_left_cm=0,
                after=profile["body_after"],
                keep_with_next=next_line_is_answer_or_option(next_raw),
            )
            continue
        if stripped.startswith("> "):
            add_paragraph(
                doc,
                stripped[2:].strip(),
                bold=True,
                after=1,
                line_spacing=1.2,
                shade="F3F3F3",
                keep_with_next=True,
            )
            continue
        if stripped.startswith("- [ ] "):
            add_paragraph(
                doc,
                "□ " + stripped[6:].strip(),
                indent_left_cm=profile["checkbox_indent"],
                after=profile["body_after"],
                keep_with_next=bool("**" in stripped and ORDERED_RE.match(next_stripped)),
            )
            continue
        if stripped.startswith("- "):
            add_paragraph(
                doc,
                "- " + stripped[2:].strip(),
                indent_left_cm=profile["bullet_indent"],
                after=profile["body_after"],
            )
            continue
        if ORDERED_RE.match(stripped):
            add_paragraph(
                doc,
                stripped,
                indent_left_cm=source_indent if source_indent is not None else profile["ordered_indent"],
                after=profile["body_after"],
                keep_with_next=next_line_is_answer_or_option(next_raw),
            )
            continue

        indented_prose = line.startswith("　　")
        add_paragraph(
            doc,
            stripped,
            bold=bool(CHINESE_SECTION_RE.match(stripped)),
            before=12.6 if previous_raw and previous_raw.startswith("　　") and not indented_prose else 0,
            indent_left_cm=source_indent,
            indent_first_line=indented_prose,
            after=profile["body_after"],
            keep_with_next=bool(
                CHINESE_SECTION_RE.match(stripped)
                or (BOLD_ONLY_RE.match(stripped) and next_stripped)
                or (stripped.endswith(("：", ":")) and next_stripped)
                or stripped.startswith("来源：")
                or next_stripped.startswith("|")
                or (
                    previous_stripped.startswith(("## ", "### "))
                    and ORDERED_RE.match(next_stripped)
                    and len(stripped) <= SHORT_INTRO_MAX_CHARS
                )
                or (
                    SCIENCE_FRAME_RE.match(stripped)
                    and SCIENCE_FRAME_RE.match(next_stripped)
                )
                or (
                    source_indent is not None
                    and next_raw is not None
                    and (next_raw.startswith("  ") or CIRCLED_OPTION_RE.match(next_stripped))
                )
            ),
        )

    if keep_start is not None:
        raise ValueError("unclosed keep-together block")
    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(output)
    return title


def validate_section_layout(section: Section) -> None:
    expected = (29.7, 21.0) if section.orientation == WD_ORIENT.LANDSCAPE else (21.0, 29.7)
    if (round(section.page_width.cm, 1), round(section.page_height.cm, 1)) != expected:
        raise RuntimeError("generated DOCX section is not A4 in its declared orientation")
    if round(section.top_margin.cm, 2) != 1.70 or round(section.bottom_margin.cm, 2) != 1.50:
        raise RuntimeError("generated DOCX has unexpected vertical margins")
    if round(section.left_margin.cm, 2) != 1.70 or round(section.right_margin.cm, 2) != 1.70:
        raise RuntimeError("generated DOCX has unexpected horizontal margins")


def validate_docx(path: Path, expected_title: str) -> None:
    for section in Document(path).sections:
        validate_section_layout(section)
    with zipfile.ZipFile(path) as zf:
        document_xml = zf.read("word/document.xml").decode("utf-8")
        if expected_title not in document_xml:
            raise RuntimeError("generated DOCX is missing the title")


def main() -> None:
    args = parse_args()
    source = args.source.resolve()
    output = args.output.resolve()
    if not source.exists():
        raise FileNotFoundError(source)
    expected_title = render_markdown(source, output, profile_name=args.profile)
    validate_docx(output, expected_title)
    print(output)


if __name__ == "__main__":
    main()
