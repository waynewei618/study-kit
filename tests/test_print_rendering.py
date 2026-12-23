"""Offline DOCX/PDF rendering tests using tmp_path; LibreOffice/Poppler guarded by skipUnless."""

from __future__ import annotations

import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from docx import Document

from study_kit import (
    DocxFontConfig,
    PrintLayoutConfig,
    RARE_HAN_FONT_FAMILY,
    RenderKindSpec,
    build_print_material as builder,
    render_docx_print as renderer,
    validate_print_material as validator,
)

HAS_LIBREOFFICE_AND_POPPLER = bool(
    shutil.which("libreoffice") and shutil.which("pdfinfo") and shutil.which("pdftotext")
)


def _write_pair(root: Path, child: str, answer: str, stem: str = "source") -> tuple[Path, Path]:
    source = root / f"{stem}.md"
    check = root / f"{stem}_answer.md"
    source.write_text(child, encoding="utf-8")
    check.write_text(answer, encoding="utf-8")
    return source, check


def _build_pair(source: Path, answer: Path, material_type: str, *, layout: PrintLayoutConfig | None = None) -> None:
    root = source.parent.parent
    temp = root / "_tmp"
    temp.mkdir(parents=True, exist_ok=True)
    pdf = temp / (source.stem + ".pdf")
    builder.render_material("handout", source, pdf, material_type=material_type, answer=answer, layout=layout)
    builder.publish({source.with_suffix(".docx"): pdf.with_suffix(".docx"), root / pdf.name: pdf}, temp)


def test_matching_table_does_not_hide_numbers_in_next_table(tmp_path: Path) -> None:
    child = (
        "# 连线与书写\n\n<!-- matching-table -->\n\n"
        "| 左 | 右 |\n| --- | --- |\n| [Q01] 对应 | 词语 |\n\n"
        "| 字 | 词 |\n| --- | --- |\n|[Q02] 读<br/>[Q03] 写<br />[Q04] 说|生字|\n\n"
        "- [Q05] 组词。\n* [Q06] 造句。\n"
    )
    answers = "# 答案\n\n" + "\n".join(f"- [Q{n:02d}] 核对答案。" for n in range(1, 7))
    source, check = _write_pair(tmp_path, child, answers)
    validator.check_markdown_pair(source, check, "general")
    output = source.with_suffix(".docx")
    renderer.render_markdown(source, output)
    doc = Document(output)
    assert doc.tables[0].cell(1, 0).text == "对应"
    assert doc.tables[1].cell(1, 0).text == "1. 读\n2. 写\n3. 说"
    assert [p.text for p in doc.paragraphs[-2:]] == ["4. 组词。", "5. 造句。"]
    assert [n for _, n, _ in validator.visible_question_entries(child)] == [None, 1, 2, 3, 4, 5]


def test_native_tables_preserve_questions_spaces_and_section_numbers(tmp_path: Path) -> None:
    child = (
        "# 表格测试\n\n### 一、词形\n\n"
        "| 原形 | 过去式 | 过去分词 |\n| --- | --- | --- |\n"
        "| do | [Q01] ________ | [Q02] ________ |\n"
        "| draw | [Q03] ________ | [Q04] ________ |\n\n"
        "### 二、解释\n\n| 左题 | 右题 |\n| --- | --- |\n"
        "| [Q05] 说明原因。<br><!-- answer-space: 2 --> | "
        "[Q06] 写出两句。<br><!-- answer-space: 2 --> |\n"
    )
    answers = "# 答案\n\n" + "\n".join(f"[Q{number:02d}] 有效答案。" for number in range(1, 7))
    source, check = _write_pair(tmp_path, child, answers)
    validator.check_markdown_pair(source, check, "general")
    output = tmp_path / "表格测试.docx"
    renderer.render_markdown(source, output)
    validator.check_docx(output, "表格测试")
    doc = Document(output)
    assert len(doc.tables) == 2
    assert doc.tables[0].rows[1].cells[1].text == "1. ________"
    assert doc.tables[0].rows[2].cells[2].text == "4. ________"
    assert doc.tables[1].rows[1].cells[0].text.startswith("1. 说明原因。")
    assert len(doc.tables[1].rows[1].cells[0].paragraphs) == 3
    assert [n for _, n, _ in validator.visible_question_entries(child)] == [1, 2, 3, 4, 1, 2]
    for bad in (
        child.replace("[Q04]", "[Q03]"),
        child.replace("[Q04] ________ |", "[Q04] ________ | 多余 |"),
    ):
        source.write_text(bad, encoding="utf-8")
        with pytest.raises(RuntimeError):
            validator.check_markdown_pair(source, check, "general")


def test_adjacent_tables_ipa_and_rare_han_font_family(tmp_path: Path) -> None:
    child = (
        "# 排版检查\n\n| 单词 | 音标 |\n| --- | --- |\n"
        "| population | /ˌpɒpjəˈleɪʃən/ |\n\n"
        "| 问题 | 作答 |\n| --- | --- |\n| 词义 𮉫 | [Q01] ________ |\n\n"
        "---\n\n## 闭卷练习\n\n[Q02] ________\n"
    )
    source = tmp_path / "排版检查.md"
    output = source.with_suffix(".docx")
    source.write_text(child, encoding="utf-8")
    renderer.render_markdown(source, output)
    doc = Document(output)
    assert doc.tables[0]._tbl.getnext().tag != doc.tables[1]._tbl.tag
    ipa = doc.tables[0].rows[1].cells[1].paragraphs[0].runs
    assert [(run.text, run.font.name) for run in ipa] == [("/ˌpɒpjəˈleɪʃən/", "DejaVu Sans")]
    rare_runs = [run for run in doc.tables[1].rows[1].cells[0].paragraphs[0].runs if run.text == "𮉫"]
    assert len(rare_runs) == 1
    assert rare_runs[0].font.name == RARE_HAN_FONT_FAMILY
    breaks = [p for p in doc.paragraphs if p.paragraph_format.page_break_before]
    assert len(breaks) == 1
    assert breaks[0].paragraph_format.keep_with_next


def test_fractions_exponents_tiers_numbers_options_and_study_blocks(tmp_path: Path) -> None:
    source = tmp_path / "综合排版.md"
    output = source.with_suffix(".docx")
    source.write_text(
        "# 综合排版\n\n<!-- material-tier: 普通版 -->\n"
        "### A. 情境与人物\n\n"
        "### 词汇自测\n\n"
        "[Q01] 计算：`1/5 a^2 − 7/15 a^2 + 8/3 a^2`。\n"
        "<!-- answer-space: 2 -->\n\n"
        "[Q02] 已知 3^a＝4，3^b＝2，则 3^{2a-b}＝________；给〔着〕落注音。\n"
        "  A. 选项一。\n  B. 选项二。\n\n"
        "- [ ] 已完成。\n",
        encoding="utf-8",
    )
    renderer.render_markdown(source, output, profile_name="english")
    with zipfile.ZipFile(output) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert xml.count("<m:f>") == 3
    assert xml.count("<m:sSup>") == 6
    assert "^" not in xml
    assert "material-tier" not in xml

    doc = Document(output)
    texts = [p.text for p in doc.paragraphs]
    assert "1. 计算：" in next(t for t in texts if t.startswith("1. "))
    assert "□ 已完成。" in texts
    opt_a = next(p for p in doc.paragraphs if p.text == "A. 选项一。")
    opt_b = next(p for p in doc.paragraphs if p.text == "B. 选项二。")
    q2 = next(p for p in doc.paragraphs if p.text.startswith("2. "))
    assert opt_a.paragraph_format.left_indent.cm > q2.paragraph_format.left_indent.cm
    assert opt_a.paragraph_format.left_indent.cm == opt_b.paragraph_format.left_indent.cm
    assert [r.text for r in q2.runs if r.underline] == ["着"]
    shading = {
        p.text: p._p.xpath("./w:pPr/w:shd")[0].get(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}fill"
        )
        for p in doc.paragraphs
        if p._p.xpath("./w:pPr/w:shd")
    }
    assert shading["A. 情境与人物"] == "EAF2F8"
    assert shading["词汇自测"] == "FFF2CC"

    # study-blocks opt-in
    source_plain = tmp_path / "plain.md"
    source_blocks = tmp_path / "blocks.md"
    body = (
        "# 复习材料\n\n## 一、Unit 1\n\n### 1. be curious\n\n"
        "**读音：**curious（/ˈkjʊəriəs/）。\n\n[Q01] 填空：________。\n"
    )
    source_plain.write_text(body, encoding="utf-8")
    source_blocks.write_text(body + "\n<!-- study-blocks -->\n", encoding="utf-8")
    renderer.render_markdown(source_plain, source_plain.with_suffix(".docx"), profile_name="english")
    renderer.render_markdown(source_blocks, source_blocks.with_suffix(".docx"), profile_name="english")
    plain_h = next(p for p in Document(source_plain.with_suffix(".docx")).paragraphs if p.text == "1. be curious")
    block_h = next(p for p in Document(source_blocks.with_suffix(".docx")).paragraphs if p.text == "1. be curious")
    assert not plain_h._p.xpath("./w:pPr/w:shd")
    assert block_h._p.xpath("./w:pPr/w:shd")
    assert block_h._p.xpath("./w:pPr/w:pBdr/w:left")
    assert block_h.runs[0].font.size > plain_h.runs[0].font.size


def test_render_material_supports_custom_tex_builder_hook(tmp_path: Path) -> None:
    calls: list[tuple[Path, Path, Path]] = []

    def custom_tex_builder(src: Path, tex: Path, md: Path) -> None:
        calls.append((src, tex, md))
        tex.write_text("\\documentclass{article}\\begin{document}ok\\end{document}", encoding="utf-8")
        md.write_text("# ok\n", encoding="utf-8")

    layout = PrintLayoutConfig(
        kinds={"custom_tex": RenderKindSpec(renderer="tex", passes=2, tex_builder=custom_tex_builder)}
    )
    src = tmp_path / "spec.json"
    src.write_text("{}", encoding="utf-8")
    pdf = tmp_path / "out" / "demo.pdf"
    with (
        patch.object(builder, "compile_xelatex") as compile_mock,
        patch.object(builder, "inspect_pdf", return_value=2) as inspect_mock,
    ):
        pages = builder.render_material("custom_tex", src, pdf, layout=layout)
    assert pages == 2
    assert calls == [(src, pdf.with_suffix(".tex"), pdf.with_suffix(".md"))]
    compile_mock.assert_called_once_with(pdf.with_suffix(".tex"), pdf, 2, label_pattern=layout.label_pattern)
    inspect_mock.assert_called_once()


@unittest.skipUnless(
    HAS_LIBREOFFICE_AND_POPPLER,
    "LibreOffice and Poppler are required for end-to-end build tests",
)
def test_render_material_uses_the_selected_profile_font(tmp_path: Path) -> None:
    source = tmp_path / "large.md"
    source.write_text(
        "# Large print\n\n最低量\n\nRead the **first** word aloud.\n\n| Letter | Word |\n| --- | --- |\n| A | Apple |\n",
        encoding="utf-8",
    )
    pdf = tmp_path / "large.pdf"
    font = DocxFontConfig(name="DejaVu Sans", size_pt=16)
    layout = PrintLayoutConfig(profiles={"general": "large"}, profile_fonts={"large": font})

    assert builder.render_material("document", source, pdf, layout=layout) == 1
    path = pdf.with_suffix(".docx")
    validator.check_docx(path, "Large print", font=font)
    with pytest.raises(RuntimeError, match="font size is not 10.5 pt"):
        validator.check_docx(path, "Large print", font=DocxFontConfig(name=font.name))
    with pytest.raises(RuntimeError, match="font is not 宋体"):
        validator.check_docx(path, "Large print")
    doc = Document(path)
    assert doc.paragraphs[0].runs[0].font.size.pt > font.size_pt
    runs = doc.paragraphs[-1].runs + doc.tables[0].cell(1, 1).paragraphs[0].runs
    assert all(run.font.name == font.name and run.font.size.pt == font.size_pt for run in runs)


@unittest.skipUnless(
    HAS_LIBREOFFICE_AND_POPPLER,
    "LibreOffice and Poppler are required for end-to-end build tests",
)
def test_validation_cli_supports_reference_content_and_odd_page_markers(tmp_path: Path) -> None:
    source, answer = _write_pair(
        tmp_path,
        "# Book price guide\n\nExample booklet: the suggested price is $10.\n",
        "# Reference notes\n\nSee the guide.\n",
    )
    pdf = tmp_path / "guide.pdf"
    assert builder.render_material("document", source, pdf, content_type="english") == 1
    command = [
        sys.executable, "-m", "study_kit.validate_print_material",
        "--material-type", "general", "--content-type", "english", "--reference-only",
        "--source-md", str(source), "--answer-md", str(answer),
        "--docx", str(pdf.with_suffix(".docx")), "--pdf", str(pdf),
    ]
    run = subprocess.run(
        [*command, "--odd-page-exempt-markers", "booklet", "quick reference"], capture_output=True, text=True, check=True
    )
    assert "MARKDOWN OK: 0 paired question(s)" in run.stdout
    assert "PDF OK" in run.stdout
    assert "odd page count" not in run.stdout
    default_run = subprocess.run(command, capture_output=True, text=True, check=True)
    assert "odd page count" in default_run.stdout


@unittest.skipUnless(
    HAS_LIBREOFFICE_AND_POPPLER,
    "LibreOffice and Poppler are required for end-to-end build tests",
)
def test_short_poem_review_is_not_a_blank_page(tmp_path: Path) -> None:
    source = tmp_path / "source" / "旧诗抽测.md"
    answer = tmp_path / "check" / source.name
    source.parent.mkdir()
    answer.parent.mkdir()
    source.write_text("# 诗词闭卷复测\n\n[Q01] 完整默写《江南》。\n<!-- answer-space: 4 -->\n", encoding="utf-8")
    answer.write_text("# 诗词闭卷复测答案\n\n[Q01] 对照教材逐字核对全文。\n", encoding="utf-8")
    _build_pair(source, answer, "general")
    assert "完整默写《江南》。" in validator.pdf_text(tmp_path / "旧诗抽测.pdf")


@unittest.skipUnless(
    HAS_LIBREOFFICE_AND_POPPLER,
    "LibreOffice and Poppler are required for end-to-end build tests",
)
def test_landscape_table_and_portrait_exercises_share_one_pdf(tmp_path: Path) -> None:
    source = tmp_path / "source" / "横向结构表.md"
    answer = tmp_path / "check" / source.name
    source.parent.mkdir()
    answer.parent.mkdir()
    child = (
        "<!-- page-orientation: landscape -->\n# 横向结构表\n\n"
        "| 肯定句 | 否定句 | 一般疑问句 |\n| --- | --- | --- |\n"
        "| She wrote. | She did not write. | Did she write? |\n\n"
        "<!-- page-orientation: portrait -->\n## 独立练习\n\n"
        "| 题目 | 作答 |\n| --- | --- |\n| 写完整谓语 | [Q01] ________ |\n"
    )
    source.write_text(child, encoding="utf-8")
    answer.write_text("# 逐题答案\n\n[Q01] has written。\n", encoding="utf-8")
    _build_pair(source, answer, "english")
    pdf = tmp_path / "横向结构表.pdf"
    assert validator.pdfinfo(pdf)[0] == 2
    assert "Did she write?" in validator.pdf_text(pdf, 1, 1)
    assert "写完整谓语" in validator.pdf_text(pdf, 2, 2)
    with pytest.raises(RuntimeError, match="orientation"):
        validator.check_pdf_page_layout(pdf, 2, child.replace("landscape", "portrait"))
    output = source.with_suffix(".docx")
    document = Document(output)
    assert [round(s.page_width.cm, 1) for s in document.sections] == [29.7, 21.0]
    document.tables[1].columns[0].width = document.sections[1].page_width
    document.save(output)
    with pytest.raises(RuntimeError, match="wider than the text area"):
        validator.check_docx(output, "横向结构表")


@unittest.skipUnless(
    HAS_LIBREOFFICE_AND_POPPLER,
    "LibreOffice and Poppler are required for end-to-end build tests",
)
def test_unnumbered_and_annotated_questions_end_to_end(tmp_path: Path) -> None:
    root1 = tmp_path / "unnumbered"
    source = root1 / "source" / "不显示题序测试.md"
    answer = root1 / "check" / source.name
    source.parent.mkdir(parents=True)
    answer.parent.mkdir(parents=True)
    child = (
        "# 不显示题序测试\n\n<!-- unnumbered-questions -->\n\n"
        "## 一、图形找数\n\n[Q01] 10 － ○ ＝ 6，○ ＝（　　）\n\n"
        "| 左题 | 右题 |\n| --- | --- |\n"
        "| [Q02] ☆ ＝（　　） | [Q03] □ ＝（　　） |\n\n"
        "## 二、比大小\n\n[Q04] 4 ＋ 5 ○ 10\n"
    )
    source.write_text(child, encoding="utf-8")
    answer.write_text("# 核对\n\n[Q01] 4。\n[Q02] 5。\n[Q03] 6。\n[Q04] 小于。\n", encoding="utf-8")
    _build_pair(source, answer, "math")
    extracted = validator.pdf_text(root1 / "不显示题序测试.pdf")
    assert "[Q" not in extracted
    assert "unnumbered-questions" not in extracted
    with pytest.raises(RuntimeError, match="missing visible rendered questions"):
        validator.check_pdf(root1 / "不显示题序测试.pdf", "不显示题序测试", child.replace("10 －", "9 －"), None)

    root2 = tmp_path / "ruby"
    source2 = root2 / "source" / "读题注音测试.md"
    answer2 = root2 / "check" / source2.name
    source2.parent.mkdir(parents=True)
    answer2.parent.mkdir(parents=True)
    child2 = (
        "# 读题注音测试\n\n"
        "[Q01] <ruby>从右数起<rt>cóng yòu shǔ qǐ</rt></ruby>，"
        "<ruby>圈出第<rt>quān chū dì</rt></ruby><phonetics>3</phonetics>"
        "<ruby>个圆<rt>gè yuán</rt></ruby>。\n\n"
        "[Q02] <pinyin>女儿<rt>nǚ ér</rt></pinyin>\n"
    )
    source2.write_text(child2, encoding="utf-8")
    answer2.write_text("# 读题注音测试核对\n\n[Q01] 从右起第3个。\n[Q02] 女儿。\n", encoding="utf-8")
    _build_pair(source2, answer2, "math")
    pdf2 = root2 / "读题注音测试.pdf"
    for before, after in (("从右", "从左"), ("shǔ", "shù"), (">3<", ">2<"), ("nǚ ér", "nǚ ěr")):
        with pytest.raises(RuntimeError, match="missing visible rendered questions"):
            validator.check_pdf(pdf2, "读题注音测试", child2.replace(before, after), None)


@unittest.skipUnless(
    HAS_LIBREOFFICE_AND_POPPLER,
    "LibreOffice and Poppler are required for end-to-end build tests",
)
def test_stacked_fractions_and_blank_middle_page(tmp_path: Path) -> None:
    root1 = tmp_path / "fractions"
    source = root1 / "source" / "正规分数测试.md"
    answer = root1 / "check" / source.name
    source.parent.mkdir(parents=True)
    answer.parent.mkdir(parents=True)
    source.write_text(
        "# 正规分数测试\n\n[Q01] 计算：`1/5 a^2 − 7/15 a^2 + 8/3 a^2`。\n"
        "<!-- answer-space: 2 -->\n\n"
        "[Q02] 已知 3^a＝4，3^b＝2，则 3^{2a-b}＝________；解方程 (2x-3)^{x+3}＝1。\n",
        encoding="utf-8",
    )
    answer.write_text("# 正规分数测试答案\n\n[Q01] `12/5 a^2`。\n[Q02] 8；x＝2 或 x＝1 或 x＝-3。\n", encoding="utf-8")
    try:
        _build_pair(source, answer, "general")
    except RuntimeError:
        failed_pdf = root1 / "_tmp" / "正规分数测试.pdf"
        print("PDF DEFAULT", repr(validator.pdf_text(failed_pdf)))
        for option in ("-raw", "-layout"):
            print("PDF", option, repr(validator.run_command(["pdftotext", option, str(failed_pdf), "-"]).stdout))
        with builder.fitz.open(failed_pdf) as doc:
            print("PDF PYMUPDF", [page.get_text() for page in doc])
        raise
    assert (root1 / "正规分数测试.pdf").is_file()

    root2 = tmp_path / "blank"
    source2 = root2 / "source" / "空白页测试.md"
    answer2 = root2 / "check" / source2.name
    source2.parent.mkdir(parents=True)
    answer2.parent.mkdir(parents=True)
    source2.write_text("# 空白页测试\n\n[Q01] 第一页问题。\n\n---\n\n---\n\n[Q02] 第三页问题。\n", encoding="utf-8")
    answer2.write_text("# 空白页测试答案\n\n[Q01] 一。\n[Q02] 二。\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="blank or nearly blank"):
        _build_pair(source2, answer2, "english")
    assert not source2.with_suffix(".docx").exists()
    assert not (root2 / "空白页测试.pdf").exists()


@unittest.skipUnless(
    HAS_LIBREOFFICE_AND_POPPLER,
    "LibreOffice and Poppler are required for end-to-end build tests",
)
def test_final_markdown_footer_and_rare_han_rendering(tmp_path: Path) -> None:
    source = tmp_path / "source" / "轻量流程测试.md"
    answer = tmp_path / "check" / source.name
    source.parent.mkdir()
    answer.parent.mkdir()
    source.write_text(
        "# 轻量流程测试\n\n## 第一部分\n[Q01] Write one complete sentence: ________.\n"
        "生僻字示例：𮉫。\n\n---\n\n## 第二部分\n[Q02] 总结所学：________。\n",
        encoding="utf-8",
    )
    answer.write_text("# 轻量流程测试答案\n\n[Q01] I read a book.\n[Q02] 说明一个收获。\n", encoding="utf-8")
    _build_pair(source, answer, "english")
    pdf = tmp_path / "轻量流程测试.pdf"
    assert pdf.is_file()
    for page in (1, 2):
        footer = f"{pdf.name} | 第 {page} 页 / 共 2 页"
        extracted = validator.pdf_text(pdf, page, page)
        assert validator.normalized_pdf_text(footer) in validator.normalized_pdf_text(extracted)
    rendered = subprocess.run(
        ["pdftotext", "-layout", str(pdf), "-"],
        check=True,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout
    assert "1. Write one complete sentence:" in rendered
    assert "2. 总结所学：" in rendered
    assert "[Q01]" not in rendered
    assert "[Q02]" not in rendered
