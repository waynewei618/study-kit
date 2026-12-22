"""Offline regression checks for phonetic text, annotation, and duplex layout."""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from study_kit import render_docx_print as renderer
from study_kit import validate_print_material as validator


def _render(root: Path, body: str) -> Path:
    source = root / "拼音测试.md"
    output = source.with_suffix(".docx")
    source.write_text("# 拼音测试\n\n" + body, encoding="utf-8")
    renderer.render_markdown(source, output)
    return output


def test_explicit_polyphonic_readings_and_neutral_tone_survive(tmp_path: Path) -> None:
    output = _render(
        tmp_path,
        "<ruby>音乐<rt>yīn yuè</rt></ruby> "
        "<ruby>乐呵呵<rt>lè hē hē</rt></ruby> "
        "<ruby>女儿<rt>nǚ ér</rt></ruby> "
        "<ruby>妈妈<rt>mā ma</rt></ruby>",
    )
    doc = Document(output)
    pairs = [
        (
            "".join(t.text for t in e.find(renderer.qn("w:rubyBase")).iter(renderer.qn("w:t"))),
            "".join(t.text for t in e.find(renderer.qn("w:rt")).iter(renderer.qn("w:t"))).strip(),
        )
        for e in doc.element.xpath("//w:ruby")
    ]
    assert pairs == list(zip("音乐乐呵呵女儿妈妈", "yīn yuè lè hē hē nǚ ér mā ma".split()))


def test_inline_form_keeps_same_word_and_diacritics(tmp_path: Path) -> None:
    output = _render(tmp_path, "<pinyin>女儿<rt>nǚ ér</rt></pinyin>")
    doc = Document(output)
    text = "".join(p.text for p in doc.paragraphs).replace("\u2060", "").replace("\u00a0", " ")
    assert "nǚ ér（女儿）" in text
    assert not doc.element.xpath("//w:ruby")


@pytest.mark.parametrize(
    "body",
    [
        "<ruby>中国<rt>zhōng</rt></ruby>",
        "<ruby>中国<rt>zhōng guó</rt></pinyin>",
        "<ruby>中国<rt>zhōng guó</ruby>",
    ],
)
def test_bad_annotation_fails_instead_of_printing_markup(tmp_path: Path, body: str) -> None:
    with pytest.raises(ValueError):
        _render(tmp_path, body)


def test_keep_block_ends_after_its_oral_question(tmp_path: Path) -> None:
    output = _render(
        tmp_path,
        "<!-- keep-together:start -->\n"
        "### 读词组\n\n| 读词 | 读词 |\n| --- | --- |\n| <ruby>妈妈<rt>mā ma</rt></ruby> | |\n\n"
        "[Q01] 遮住拼音读词。\n<!-- answer-space: oral -->\n"
        "<!-- keep-together:end -->\n### 下一组\n后续内容\n",
    )
    doc = Document(output)
    question = next(p for p in doc.paragraphs if "遮住" in p.text)
    assert not question.paragraph_format.keep_with_next
    assert doc.tables[0].rows[-1].cells[0].paragraphs[0].paragraph_format.keep_with_next
    assert "keep-together" not in "".join(p.text for p in doc.paragraphs)


@pytest.mark.parametrize(
    "body",
    [
        "<!-- keep-together:start -->\n内容",
        "<!-- keep-together:end -->",
        "<!-- keep-together:start -->\n<!-- keep-together:start -->",
    ],
)
def test_unbalanced_keep_block_fails(tmp_path: Path, body: str) -> None:
    with pytest.raises(ValueError):
        _render(tmp_path, body)


def test_four_column_pinyin_keeps_readable_fonts_and_equal_widths(tmp_path: Path) -> None:
    output = _render(
        tmp_path,
        "| 读词 | 读词 | 读词 | 读词 |\n| --- | --- | --- | --- |\n"
        "| <ruby>上<rt>shàng</rt></ruby> | <ruby>一<rt>yī</rt></ruby> | "
        "<ruby>妈妈<rt>mā ma</rt></ruby> | <ruby>学校<rt>xué xiào</rt></ruby> |\n",
    )
    doc = Document(output)
    table = doc.tables[0]
    widths = [column.width.twips for column in table.columns]
    assert max(widths) - min(widths) <= 2
    for cell in table.rows[1].cells:
        assert cell.paragraphs[0].paragraph_format.space_before.pt == 1
    for ruby in doc.element.xpath("//w:ruby"):
        for tag, size in (("w:rt", "24"), ("w:rubyBase", "32")):
            assert next(ruby.find(renderer.qn(tag)).iter(renderer.qn("w:sz"))).get(renderer.qn("w:val")) == size


def test_han_writing_prompts_keep_large_type_and_answer_space(tmp_path: Path) -> None:
    cells = [f"<!-- answer-space: 1 --><br>[Q{i:02d}] <han>妈妈</han>" for i in range(1, 11)]
    body = "| " + " | ".join([""] * 5) + " |\n| " + " | ".join(["---"] * 5) + " |\n"
    body += "\n".join("| " + " | ".join(cells[i : i + 5]) + " |" for i in (0, 5))
    output = _render(tmp_path, body)
    validator.check_docx(output, "拼音测试")
    doc = Document(output)
    assert not doc.element.xpath("//w:ruby")
    assert len(doc.tables[0].rows) == 2
    assert (
        doc.tables[0].rows[0]._tr.find("w:trPr/w:tblHeader", doc.tables[0].rows[0]._tr.nsmap).get(
            renderer.qn("w:val")
        )
        == "0"
    )
    for row in doc.tables[0].rows:
        for cell in row.cells:
            assert [p.text for p in cell.paragraphs] == ["\u00a0", "妈妈"]
            assert cell.paragraphs[0].paragraph_format.line_spacing.pt == 24
            han = next(run for run in cell.paragraphs[1].runs if run.text == "妈妈")
            assert han.font.size.pt == 16
    entries = validator.visible_question_entries(body + "\n[Q11] 口头读词。")
    assert [n for _, n, _ in entries] == [None] * 10 + [1]
    assert len(validator.question_items(body, "child")) == 10


def test_matching_circles_align_without_frames_or_numbers(tmp_path: Path) -> None:
    cells = [
        f"[Q{i:02d}] <phonetics>{p}</phonetics>\t○<br><br><han>{w}</han>\t○"
        for i, (p, w) in enumerate([("mǎ", "大"), ("dà", "马"), ("hé", "个"), ("gè", "禾")], 1)
    ]
    body = "<!-- matching-table -->\n\n| | | | |\n| --- | --- | --- | --- |\n| " + " | ".join(cells) + " |\n\n[Q05] 普通题。"
    output = _render(tmp_path, body)
    validator.check_docx(output, "拼音测试")
    doc = Document(output)
    table = doc.tables[0]
    assert table._tbl.xpath("./w:tblPr/w:tblBorders/*/@w:val") == ["nil"] * 6
    for cell, (p, w) in zip(table.rows[0].cells, [("mǎ", "大"), ("dà", "马"), ("hé", "个"), ("gè", "禾")]):
        assert [paragraph.text for paragraph in cell.paragraphs] == [p + "\t○", "", w + "\t○"]
        upper, lower = cell.paragraphs[0], cell.paragraphs[2]
        assert upper.paragraph_format.tab_stops[0].position == lower.paragraph_format.tab_stops[0].position
    assert [number for _, number, _ in validator.visible_question_entries(body)] == [None] * 4 + [1]
    assert "1. 普通题。" in [p.text for p in doc.paragraphs]
    assert "matching-table" not in "\n".join(p.text for p in doc.paragraphs)


DUPLEX_SOURCE = (
    "# 拼音\n\n## a o e（原稿第2页·正面）\n"
    "<ruby>妈妈<rt>mā ma</rt></ruby>\n"
    "[Q01] 读妈妈。\n---\n## a o e（原稿第2页·背面）\n"
    "<phonetics>ā　á</phonetics>\n[Q02] 读音节。\n"
)
DUPLEX_PAGES = [
    "a o e（原稿第2页·正面）\nmā ma\n妈妈\n1. 读妈妈。",
    "a o e（原稿第2页·背面）\nā á\n2. 读音节。",
]


def test_duplex_source_pages_contracts() -> None:
    validator.check_duplex_source_pages(DUPLEX_SOURCE, DUPLEX_PAGES)
    source = DUPLEX_SOURCE.replace("[Q02] 读音节。", "[Q02] <han>妈妈</han>")
    validator.check_duplex_source_pages(source, [DUPLEX_PAGES[0], DUPLEX_PAGES[1].replace("2. 读音节。", "妈妈")])

    source_sub = DUPLEX_SOURCE.replace(
        "[Q02] 读音节。", "<ruby>美丽的<rt>měi lì de</rt></ruby>\n[Q02] <han>美丽</han>"
    )
    pages_sub = [DUPLEX_PAGES[0], DUPLEX_PAGES[1].replace("2. 读音节。", "měi lì de\n美丽的\n美丽")]
    validator.check_duplex_source_pages(source_sub, pages_sub)
    with pytest.raises(RuntimeError, match="annotated or phonetic item"):
        validator.check_duplex_source_pages(source_sub, [pages_sub[0], pages_sub[1].removesuffix("\n美丽")])

    with pytest.raises(RuntimeError, match="exactly 2"):
        validator.check_duplex_source_pages(DUPLEX_SOURCE, DUPLEX_PAGES + ["溢出内容"])
    for pages in (DUPLEX_PAGES[::-1], [DUPLEX_PAGES[0] + "原稿第3页·正面", DUPLEX_PAGES[1]]):
        with pytest.raises(RuntimeError, match="wrong or mixed"):
            validator.check_duplex_source_pages(DUPLEX_SOURCE, pages)
    for item in ("1. 读妈妈。", "\n妈妈\n", "mā ma", "ā á"):
        with pytest.raises(RuntimeError, match="missing"):
            validator.check_duplex_source_pages(DUPLEX_SOURCE, [p.replace(item, "") for p in DUPLEX_PAGES])
    for bad in (
        DUPLEX_SOURCE.replace("背面", "正面"),
        DUPLEX_SOURCE + DUPLEX_SOURCE.replace("第2页", "第4页"),
    ):
        with pytest.raises(RuntimeError, match="consecutive front/back"):
            validator.check_duplex_source_pages(bad, DUPLEX_PAGES)
    validator.check_duplex_source_pages("# 普通讲义\n[Q01] 说一说。", ["普通单页"])
