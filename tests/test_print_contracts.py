"""Offline tests for print validation contracts, Publication, fonts, and helpers."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from study_kit import (
    DEFAULT_MATERIAL_PROFILES,
    RARE_HAN_FONT_FAMILY,
    RARE_HAN_FONT_FILENAME,
    Publication,
    check_delivery_directory,
    check_markdown_pair,
    check_pdf,
    libreoffice_environment,
    printable_math,
    publish,
    rare_han_font_bytes,
)


def _write_pair(root: Path, child: str, answer: str, stem: str = "sample") -> tuple[Path, Path]:
    source = root / f"{stem}.md"
    check = root / f"{stem}_answer.md"
    source.write_text(child, encoding="utf-8")
    check.write_text(answer, encoding="utf-8")
    return source, check


def test_agent_may_choose_any_sections_and_question_types(tmp_path: Path) -> None:
    child = (
        "# 自主结构示例\n\n## 先理解\n可自由组织。\n\n"
        "[Q01] 用一句话解释核心概念：________。\n\n"
        "## 再应用\n[Q02] 根据材料完成任务：________。\n"
    )
    answer = "# 自主结构示例答案\n\n[Q01] 准确说明概念即可。\n[Q02] 内容完整。\n"
    source, check = _write_pair(tmp_path, child, answer)
    for material_type in DEFAULT_MATERIAL_PROFILES:
        messages = check_markdown_pair(source, check, material_type)
        assert "2 paired question(s)" in messages[0]


def test_estimated_completion_times_rejected_but_actual_times_allowed(tmp_path: Path) -> None:
    base_child = "# 测试材料\n\n{extra}\n\n[Q01] 作答：________。\n"
    base_answer = "# 测试材料答案\n\n{extra}\n\n[Q01] 参考答案。\n"
    for timing in (
        "预计完成：35—40 分钟",
        "预计用时：30分钟",
        "建议用时：20分钟",
        "预估耗时：半小时",
        "预计30分钟完成",
        "参考时长：20分钟",
    ):
        source, check = _write_pair(tmp_path, base_child.format(extra=timing), base_answer.format(extra=""))
        with pytest.raises(RuntimeError, match="estimated completion times"):
            check_markdown_pair(source, check, "general")
        source, check = _write_pair(tmp_path, base_child.format(extra=""), base_answer.format(extra=timing))
        with pytest.raises(RuntimeError, match="estimated completion times"):
            check_markdown_pair(source, check, "general")

    source, check = _write_pair(
        tmp_path,
        base_child.format(extra="开始：________　结束：________\n列车行驶用时30分钟。"),
        base_answer.format(extra="实际用时：完成后按起止时间记录。"),
    )
    check_markdown_pair(source, check, "general")


def test_math_fractions_exponents_and_latex_delimiters(tmp_path: Path) -> None:
    answer = "# 数学答案\n\n[Q01] 答案。\n"
    source, check = _write_pair(tmp_path, "# 数学\n\n[Q01] 已知 x＋1/x＝4。\n", answer)
    with pytest.raises(RuntimeError, match="raw slash fraction '1/x'"):
        check_markdown_pair(source, check, "math")

    source, check = _write_pair(tmp_path, "# 数学\n\n[Q01] 已知 `x＋1/x＝4`。\n", answer)
    check_markdown_pair(source, check, "math")

    source, check = _write_pair(tmp_path, "# 数学\n\n[Q01] 计算 $x + 1$。\n", answer)
    with pytest.raises(RuntimeError, match="raw LaTeX math delimiter"):
        check_markdown_pair(source, check, "math")

    source, check = _write_pair(tmp_path, "# 数学\n\n[Q01] 计算 x²。\n", answer)
    with pytest.raises(RuntimeError, match="Unicode superscript"):
        check_markdown_pair(source, check, "math")

    source, check = _write_pair(tmp_path, "# 数学\n\n[Q01] 计算 x^12。\n", answer)
    with pytest.raises(RuntimeError, match="unbraced multi-character exponent"):
        check_markdown_pair(source, check, "math")


def test_english_prices_allowed_and_math_delimiters_rejected(tmp_path: Path) -> None:
    source, check = _write_pair(
        tmp_path,
        "# Book sale\nSpend over $50 for a $10 gift card.\n[Q01] You win ________.\n",
        "# Key\n[Q01] A $10 gift card.\n",
    )
    check_markdown_pair(source, check, "english")
    with pytest.raises(RuntimeError, match="raw LaTeX math delimiter"):
        check_markdown_pair(source, check, "math")

    for expr in ("$x$", "$2 + 3$", "$$"):
        source.write_text(f"# Book sale\n[Q01] $10 and {expr}\n", encoding="utf-8")
        with pytest.raises(RuntimeError, match="raw LaTeX math delimiter"):
            check_markdown_pair(source, check, "english")


def test_extra_checker_and_reference_only_hooks(tmp_path: Path) -> None:
    source, check = _write_pair(tmp_path, "# 查阅版\n\n## 要点\n纯查阅内容。\n", "# 查阅答案\n\n无题。\n")
    with pytest.raises(RuntimeError, match="at least one"):
        check_markdown_pair(source, check, "english")

    seen: list[list[str]] = []

    def hook(_s: Path, _a: Path, _st: str, _at: str, ids: list[str]) -> list[str]:
        seen.append(ids)
        return ["CUSTOM OK"]

    messages = check_markdown_pair(source, check, "english", reference_only=True, extra_checker=hook)
    assert "CUSTOM OK" in messages
    assert seen == [[]]


def test_question_ids_placeholders_asterisks_and_answer_line(tmp_path: Path) -> None:
    answer = "# 答案\n\n[Q01] 一。\n"
    for child, pattern in (
        ("# 题面\n\n[Q01] 一。\n[Q02] 二。\n", "question ids"),
        ("# 题面\n\n[Q01] 参考 [Q01]。\n", r"\[Qxx\]"),
        ("# 题面\n\n*斜体*\n[Q01] 一。\n", "single asterisk"),
        ("# 题面\n\n{{TODO}}\n[Q01] 一。\n", "placeholder"),
        ("# 题面\n\n| A | B |\n| --- | --- |\n[Q01] 一。\n", "at least one data row"),
        ("# 题面\n\n[Q01] 一。\n答案：A\n", "answer line"),
    ):
        source, check = _write_pair(tmp_path, child, answer)
        with pytest.raises(RuntimeError, match=pattern):
            check_markdown_pair(source, check, "english")


def test_check_pdf_ignored_terms_filters_configured_names(tmp_path: Path) -> None:
    pdf = tmp_path / "sheet.pdf"
    pdf.write_bytes(b"placeholder")
    footer = "sheet.pdf | 第 1 页 / 共 1 页"
    raw_text = f"标题\nCustomStudentName\n{footer}\f"
    with (
        patch("study_kit.validate_print_material.pdfinfo", return_value=(1, 595.28, 841.89)),
        patch("study_kit.validate_print_material.pdf_text", return_value=raw_text),
        patch("study_kit.validate_print_material.check_pdf_page_layout"),
        patch("study_kit.validate_print_material.run_command") as run_cmd,
    ):
        run_cmd.return_value.stdout = raw_text
        # Without ignored_terms, CustomStudentName is 17 chars (<20), so add 5 chars to test exact filtering.
        raw_text_long = f"标题\nCustomStudentName12345\n{footer}\f"
        with patch("study_kit.validate_print_material.pdf_text", return_value=raw_text_long):
            check_pdf(pdf, "标题", "# 标题", None)
            with pytest.raises(RuntimeError, match="blank or nearly blank"):
                check_pdf(pdf, "标题", "# 标题", None, ignored_terms=("CustomStudentName12345",))


def test_rare_han_font_resource_and_libreoffice_env(tmp_path: Path) -> None:
    data = rare_han_font_bytes()
    assert len(data) > 0
    assert RARE_HAN_FONT_FAMILY == "StudyKit Rare Han"
    env = libreoffice_environment(tmp_path)
    conf = Path(env["FONTCONFIG_FILE"])
    assert conf.is_file()
    assert (tmp_path / "fonts" / RARE_HAN_FONT_FILENAME).read_bytes() == data
    assert str(tmp_path / "fonts") in conf.read_text(encoding="utf-8")


def test_printable_math_and_delivery_directory(tmp_path: Path) -> None:
    assert printable_math(r"结果 $\frac{3}{5}\times \frac{1}{1.5x}$") == "结果 `3/5`× `(1)/(1.5x)`"
    with pytest.raises(ValueError, match="核对稿"):
        printable_math(r"$\sqrt{2}$")

    delivery = tmp_path / "delivery"
    delivery.mkdir()
    (delivery / "a.pdf").write_bytes(b"%PDF")
    check_delivery_directory(delivery)
    (delivery / "stray.txt").write_text("bad", encoding="utf-8")
    with pytest.raises(RuntimeError, match="only PDF"):
        check_delivery_directory(delivery)


def test_publish_failure_restores_previous_files(tmp_path: Path) -> None:
    old = tmp_path / "old.docx"
    pdf = tmp_path / "old.pdf"
    new = tmp_path / "new.docx"
    old.write_text("old-docx", encoding="utf-8")
    pdf.write_text("old-pdf", encoding="utf-8")
    new.write_text("new-docx", encoding="utf-8")
    with pytest.raises(FileNotFoundError):
        publish({old: new, pdf: tmp_path / "missing.pdf"}, tmp_path)
    assert old.read_text(encoding="utf-8") == "old-docx"
    assert pdf.read_text(encoding="utf-8") == "old-pdf"


def test_publication_two_phase_staging_whitelist_and_approval(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    temp = tmp_path / "stage"
    pending = tmp_path / "pending"
    root.mkdir()
    temp.mkdir()
    src = root / "inputs" / "a.md"
    src.parent.mkdir(parents=True)
    src.write_text("v1", encoding="utf-8")

    with pytest.raises(ValueError, match="allowed_roots"):
        Publication(root, temp, allowed_roots=(), pending_dir=pending)
    with pytest.raises(ValueError, match="安全"):
        Publication(root, temp, allowed_roots=("../escape",), pending_dir=pending)

    pub = Publication(root, temp, allowed_roots=("outputs", "archive/docs"), pending_dir=pending)
    pub.source("inputs/a.md")
    with pytest.raises(ValueError, match="禁止写入"):
        pub.stage(root / "other" / "x.pdf")

    target = root / "outputs" / "001_demo.pdf"
    staged = pub.stage(target)
    staged.write_bytes(b"pdf-bytes")
    pub.handouts(root / "outputs")
    pub.pages["outputs/001_demo.pdf"] = 1

    preview = pub.finish("task-1", {"note": "demo"})
    assert preview["status"] == "待目检"
    assert not target.exists()

    # Changed numbered handout blocks approval
    other = root / "outputs" / "001_other.pdf"
    other.parent.mkdir(parents=True, exist_ok=True)
    other.write_bytes(b"occupied")
    with pytest.raises(ValueError, match="编号"):
        pub.approve("task-1", preview["approval"])
    other.unlink()

    # Changed input blocks approval
    src.write_text("v2", encoding="utf-8")
    with pytest.raises(ValueError, match="已变更"):
        pub.approve("task-1", preview["approval"])
    src.write_text("v1", encoding="utf-8")

    # Tampered staged output blocks approval
    staged_pending = Path(preview["directory"]) / "outputs" / "001_demo.pdf"
    staged_pending.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="验收清单"):
        pub.approve("task-1", preview["approval"])
    staged_pending.write_bytes(b"pdf-bytes")

    # Fresh temp dir for approve publishes cleanly
    approve_temp = tmp_path / "approve_stage"
    approve_temp.mkdir()
    pub2 = Publication(root, approve_temp, allowed_roots=("outputs", "archive/docs"), pending_dir=pending)
    result = pub2.approve("task-1", preview["approval"])
    assert result["status"] == "完成"
    assert target.read_bytes() == b"pdf-bytes"
    assert not Path(preview["directory"]).exists()
