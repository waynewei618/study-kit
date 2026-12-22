"""Offline regression tests for parameterized grading report validation."""

from __future__ import annotations

import pytest

from study_kit import validate_grading_report as validator
from study_kit.validate_grading_report import GradingReportConfig

STUDENT = "SampleStudent"
CONFIG = GradingReportConfig(student=STUDENT)

BASE_BASIS = """- 当天计划：语文练习。
- 已检查材料按标准答案归类：
- 答案组 A：语文练习
  - 共用答案/判定依据：`print/语文/check/sample.md`。
  - 材料：语文练习 `语文.jpg`
    - 标准答案/判定依据：使用答案组 A 的共用答案。
{extra_basis}- 视觉核验：已逐张打开原始分辨率文件；所有异常项均已查看局部放大；转写与答案对照分开完成。
- 缺失项：无。"""

BASE_ITEM = f"""- **题序：一、练习第1题｜判定：错误**
  - {STUDENT} 作答：错
  - 证据定位：`语文.jpg`｜一、练习第1题｜原图和局部放大已复核｜转写方式：逐字｜判定依据：标准答案
  - 问题：答案不一致。
  - 正确答案/订正：改为正确答案。"""

SUMMARY = f"""{STUDENT}，今天共检查 1 张照片，发现错误 {{errors}} 题（项）、部分正确 0 题（项）、有疑问 0 题（项）。

需要订正：

1. {{correction}}

需要补拍或确认：

1. 无。"""


def build_report(
    *,
    item: str = BASE_ITEM,
    extra_basis: str = "",
    extra_details: str = "",
    correction: str = "语文一、练习第1题：订正。",
    errors: int = 1,
) -> str:
    basis = BASE_BASIS.format(extra_basis=extra_basis)
    return f"""# 2026-09-05 作业批改结果

## 1、批改依据

{basis}

## 2、作业详情

### 2.1 语文练习

{item}
{extra_details}

## 3、总结

{SUMMARY.format(errors=errors, correction=correction)}
"""


def media_report(suffix: str) -> str:
    text = build_report().replace("语文.jpg", f"work/2026-09-05/作业{suffix}")
    kind = validator.material_kind(f"作业{suffix}", CONFIG.media_suffixes)
    if kind == "视觉":
        return text
    audit = "- 视觉核验：已逐张打开原始分辨率文件；所有异常项均已查看局部放大；转写与答案对照分开完成。"
    replacement = {
        "文档": "- 文档核验：已打开原文档，核实页码或段落；转写与答案对照分开完成。",
        "音频": "- 音频核验：已核对原音频，异常处完成片段复听；转写与答案对照分开完成。",
    }[kind]
    text = text.replace(audit, replacement)
    text = text.replace("原图和局部放大已复核", CONFIG.review_phrases[kind])
    position = "第 2 页，一、练习第1题" if kind == "文档" else "00:12—00:18，第2句"
    return text.replace("｜一、练习第1题｜", f"｜{position}｜")


def uncertain_report(suffix: str) -> str:
    text = media_report(suffix)
    kind = validator.material_kind(f"作业{suffix}", CONFIG.media_suffixes)
    audio = kind == "音频"
    mode = "听辨不确定" if audio else "视觉不确定"
    marker = "[无法听清]" if audio else "[无法辨认]"
    reason = {
        "视觉": "已查看原图和局部放大后仍因失焦无法辨认。",
        "文档": "已查看原文档对应位置并放大后仍因扫描缺损无法辨认。",
        "音频": "已复听原音频对应片段后仍因噪声无法听清。",
    }[kind]
    text = text.replace("判定：错误", "判定：有疑问").replace(f"{STUDENT} 作答：错", f"{STUDENT} 作答：{marker}")
    text = text.replace("转写方式：逐字", f"转写方式：{mode}")
    text = text.replace("  - 问题：答案不一致。", f"  - 疑问类型：{mode}\n  - 问题：{reason}")
    text = text.replace("错误 1 题", "错误 0 题").replace("有疑问 0 题", "有疑问 1 题")
    return text.replace("改为正确答案。", "补录对应片段。" if audio else "补拍对应位置。")


def test_valid_minimal_report_passes() -> None:
    assert validator.validate_report_text(build_report(), CONFIG)["错误"] == 1


def test_custom_config_overrides_student_headings_and_audit_tokens() -> None:
    custom = GradingReportConfig(
        student="Alex",
        headings=("一、依据", "二、明细", "三、结论"),
        review_phrases={"视觉": "人工复看原图", "文档": "原文档已核对", "音频": "原音频已复听"},
        audit_tokens={"视觉": ("已复看",), "文档": ("原文档",), "音频": ("原音频",)},
    )
    report = (
        build_report()
        .replace(STUDENT, "Alex")
        .replace("## 1、批改依据", "## 一、依据")
        .replace("## 2、作业详情", "## 二、明细")
        .replace("## 3、总结", "## 三、结论")
        .replace("原图和局部放大已复核", "人工复看原图")
        .replace("已逐张打开原始分辨率文件；所有异常项均已查看局部放大；转写与答案对照分开完成。", "已复看原图。")
    )
    assert validator.validate_report_text(report, custom)["错误"] == 1
    with pytest.raises(ValueError, match="student"):
        GradingReportConfig(student="  ")
    with pytest.raises(ValueError, match="headings"):
        GradingReportConfig(student="Alex", headings=("only-one",))  # type: ignore[arg-type]


@pytest.mark.parametrize("locator", ["Q01", "[Q01]"])
def test_internal_q_id_is_rejected_from_item_locator(locator: str) -> None:
    item = BASE_ITEM.replace("一、练习第1题", locator)
    with pytest.raises(RuntimeError, match="不能使用答案内部 Qxx 编号"):
        validator.validate_report_text(build_report(item=item), CONFIG)


def test_internal_q_id_is_rejected_from_summary() -> None:
    with pytest.raises(RuntimeError, match="总结订正或补交清单"):
        validator.validate_report_text(build_report(correction="语文 Q01：订正。"), CONFIG)


@pytest.mark.parametrize(
    "mode,answer",
    [("逐字", "订"), ("空白", "空白。"), ("内容摘要", "内容摘要（非逐字引语）：补一个字")],
)
@pytest.mark.parametrize("correction", [False, True])
def test_student_answers_and_corrections(mode: str, answer: str, correction: bool) -> None:
    item = BASE_ITEM.replace("转写方式：逐字", f"转写方式：{mode}")
    if correction:
        item = item.replace("练习第1题", "改错第1题")
        answer_text = f"题面：定；{STUDENT} 订正：{answer}"
    else:
        answer_text = answer
    item = item.replace("作答：错", f"作答：{answer_text}")
    validator.validate_report_text(build_report(item=item), CONFIG)


@pytest.mark.parametrize("suffix", [".jpg", ".docx", ".wav"])
def test_uncertain_modes_across_media(suffix: str) -> None:
    assert validator.validate_report_text(uncertain_report(suffix), CONFIG)["有疑问"] == 1


def test_ambiguous_or_mixed_authorship_is_rejected() -> None:
    other = BASE_ITEM.replace("第1题", "第2题").replace(STUDENT, "OtherStudent")
    reports = (
        build_report().replace(STUDENT, "OtherStudent"),
        build_report().replace(f"{STUDENT} 作答", "学生 作答"),
        build_report().replace(f"{STUDENT}，", "OtherStudent，"),
        build_report().replace(f"{STUDENT}，", "**OtherStudent**，"),
        build_report().replace(f"{STUDENT}，", "学生，"),
        build_report().replace("作答：错", "作答：错\n  - OtherStudent 作答：错"),
        build_report().replace("作答：错", f"作答：错\n  - {STUDENT} 作答：错"),
        build_report(item=BASE_ITEM + "\n\n" + other, errors=2),
    )
    for report in reports:
        with pytest.raises(RuntimeError):
            validator.validate_report_text(report, CONFIG)


@pytest.mark.parametrize(
    "value",
    [
        "错",
        "题面：字；OtherStudent 订正：词",
        f"题面：；{STUDENT} 订正：词",
        f"题面：字；{STUDENT} 订正：",
        f"题面：字；{STUDENT} 订正：词；OtherStudent 订正：词",
    ],
)
def test_correction_requires_problem_and_matching_nonempty_response(value: str) -> None:
    item = BASE_ITEM.replace("练习第1题", "订正第1题").replace("作答：错", f"作答：{value}")
    with pytest.raises(RuntimeError, match="订正/改错"):
        validator.validate_report_text(build_report(item=item), CONFIG)


def test_only_the_response_determines_the_transcription_mode() -> None:
    report = uncertain_report(".jpg").replace(
        "作答：[无法辨认]", f"作答：题面：[无法辨认]；{STUDENT} 订正：句子"
    )
    with pytest.raises(RuntimeError, match="无法辨认"):
        validator.validate_report_text(report, CONFIG)
    validator.validate_report_text(
        uncertain_report(".jpg").replace("作答：", "作答：内容摘要（非逐字引语）："), CONFIG
    )
    validator.validate_report_text(
        build_report().replace("作答：错", f"作答：题面：[无法辨认]；{STUDENT} 订正：错"), CONFIG
    )
    with pytest.raises(RuntimeError, match="空白"):
        validator.validate_report_text(
            build_report().replace("作答：错", f"作答：题面：字；{STUDENT} 订正：空白"), CONFIG
        )


def test_supported_media_use_their_own_evidence_rules() -> None:
    for suffixes in CONFIG.media_suffixes.values():
        for suffix in suffixes:
            assert validator.validate_report_text(media_report(suffix), CONFIG)["错误"] == 1


@pytest.mark.parametrize("suffix", [".jpg", ".pdf", ".docx", ".m4a"])
def test_media_uncertainties_pass_with_matching_review(suffix: str) -> None:
    assert validator.validate_report_text(uncertain_report(suffix), CONFIG)["有疑问"] == 1


@pytest.mark.parametrize(
    "old,new,error",
    [
        ("原音频和对应片段已复听", "原图和局部放大已复核", "音频复核声明"),
        ("00:12—00:18", "开始处", "mm:ss"),
        ("00:12—00:18", "00:99", "mm:ss"),
    ],
)
def test_audio_rejects_photo_review_and_missing_timestamp(old: str, new: str, error: str) -> None:
    report = media_report(".m4a").replace(old, new)
    with pytest.raises(RuntimeError, match=error):
        validator.validate_report_text(report, CONFIG)


def test_document_requires_page_or_paragraph() -> None:
    validator.validate_report_text(media_report(".docx").replace("第 2 页", "第 12 段"), CONFIG)
    with pytest.raises(RuntimeError, match="第 N 页或第 N 段"):
        validator.validate_report_text(media_report(".pdf").replace("第 2 页，", ""), CONFIG)


@pytest.mark.parametrize("suffix,label", [(".pdf", "文档"), (".wav", "音频")])
def test_document_and_audio_require_their_own_audit(suffix: str, label: str) -> None:
    report = media_report(suffix).replace(f"- {label}核验：", "- 其他核验：")
    with pytest.raises(RuntimeError, match=f"{label}核验"):
        validator.validate_report_text(report, CONFIG)


@pytest.mark.parametrize("suffix,source", [(".pdf", "原文档"), (".wav", "原音频")])
def test_document_and_audio_audits_identify_original_source(suffix: str, source: str) -> None:
    with pytest.raises(RuntimeError, match="核验记录缺少"):
        validator.validate_report_text(media_report(suffix).replace(source, "材料", 1), CONFIG)


def test_mixed_media_and_unchecked_audio() -> None:
    report = build_report(
        extra_basis="""- 答案组 B：朗读
  - 共用答案/判定依据：教材第2页。
  - 材料：`朗读.mp3`
    - 标准答案/判定依据：使用答案组 B。
- 音频核验：已核对原音频，异常处完成片段复听；转写与答案对照分开完成。
"""
    )
    validator.validate_report_text(report, CONFIG)
    with pytest.raises(RuntimeError, match="音频核验"):
        validator.validate_report_text(report.replace("- 音频核验：", "- 其他核验："), CONFIG)
    validator.validate_report_text(
        build_report().replace("- 缺失项：无。", "- 缺失项：`朗读.mp3` 已收到，未检查。"), CONFIG
    )


def test_unknown_format_and_directory_mismatch_rejected() -> None:
    with pytest.raises(RuntimeError, match="不支持的批改证据文件类型"):
        validator.validate_report_text(build_report().replace("语文.jpg", "作业.xlsx"), CONFIG)
    report = media_report(".pdf").replace(
        "证据定位：`work/2026-09-05/作业.pdf`",
        "证据定位：`work/2026-09-04/作业.pdf`",
    )
    with pytest.raises(RuntimeError, match="未列入批改依据材料"):
        validator.validate_report_text(report, CONFIG)


def test_uncertainty_thresholds_and_summary_checks() -> None:
    for old, new, error in (
        ("[无法听清]", "可能是某词", "无法听清"),
        ("已复听原音频对应片段后", "听了一遍", "已复听原音频对应片段后"),
        ("疑问类型：听辨不确定", "疑问类型：视觉不确定", "证据类型或转写方式不一致"),
    ):
        with pytest.raises(RuntimeError, match=error):
            validator.validate_report_text(uncertain_report(".wav").replace(old, new), CONFIG)
    for suffix in (".jpg", ".m4a"):
        report = uncertain_report(suffix).replace("判定：有疑问", "判定：错误")
        report = "\n".join(line for line in report.splitlines() if not line.startswith("  - 疑问类型："))
        with pytest.raises(RuntimeError, match="必须判为“有疑问”"):
            validator.validate_report_text(report, CONFIG)
    for suffix, request in ((".jpg", "补拍该题"), (".wav", "补录该句")):
        report = media_report(suffix).replace("判定：错误", "判定：有疑问")
        report = report.replace("  - 问题：答案不一致。", "  - 疑问类型：答案来源缺失\n  - 问题：无可靠答案。")
        report = report.replace("改为正确答案。", request)
        with pytest.raises(RuntimeError, match="不得要求用户"):
            validator.validate_report_text(report, CONFIG)
    with pytest.raises(RuntimeError, match="疑问类型格式不合法"):
        validator.validate_report_text(
            uncertain_report(".jpg").replace("疑问类型：视觉不确定", "疑问类型：不太确定"), CONFIG
        )
    with pytest.raises(RuntimeError, match="不一致"):
        validator.validate_report_text(build_report(errors=2), CONFIG)
    with pytest.raises(RuntimeError, match="重复记录同一证据位置"):
        validator.validate_report_text(build_report(item=BASE_ITEM + "\n\n" + BASE_ITEM, errors=2), CONFIG)
    with pytest.raises(RuntimeError, match="格式不完整"):
        validator.validate_report_text(
            build_report(item=BASE_ITEM.replace("｜判定：错误**", "｜判定：错误")), CONFIG
        )


def test_all_correct_sections_and_blank_rules() -> None:
    report = build_report(item="未发现错误、部分正确或有疑问的题目。", errors=0).replace("### 2.1 语文练习\n\n", "")
    validator.validate_report_text(report, CONFIG)
    with pytest.raises(RuntimeError, match="总结须向"):
        validator.validate_report_text(report.replace(STUDENT, "OtherStudent"), CONFIG)
    with pytest.raises(RuntimeError, match="全对任务不得生成空小节"):
        validator.validate_report_text(build_report(extra_details="\n\n### 2.2 阅读记录\n\n全部正确。"), CONFIG)
    with pytest.raises(RuntimeError, match="从 2.1 连续递增"):
        validator.validate_report_text(build_report().replace("### 2.1", "### 2.2"), CONFIG)
    with pytest.raises(RuntimeError, match="所属的 2.x 作业小节"):
        validator.validate_report_text(
            build_report(item="").replace("### 2.1 语文练习", BASE_ITEM + "\n\n### 2.1 语文练习"),
            CONFIG,
        )
    with pytest.raises(RuntimeError, match="字段应恰好出现一次且非空"):
        validator.validate_report_text(
            build_report(item=BASE_ITEM.replace(f"{STUDENT} 作答：错", f"{STUDENT} 作答：")), CONFIG
        )
    validator.validate_report_text(
        build_report(
            item=BASE_ITEM.replace(f"{STUDENT} 作答：错", f"{STUDENT} 作答：空白").replace(
                "转写方式：逐字", "转写方式：空白"
            )
        ),
        CONFIG,
    )
