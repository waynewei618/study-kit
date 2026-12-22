#!/usr/bin/env python3
"""Validate report structure and image, document and audio evidence records."""

from __future__ import annotations

import argparse
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MEDIA_SUFFIXES: dict[str, tuple[str, ...]] = {
    "视觉": (".jpg", ".jpeg", ".png", ".webp"),
    "文档": (".pdf", ".doc", ".docx"),
    "音频": (".ogg", ".mp3", ".wav", ".m4a", ".opus"),
}
DEFAULT_REVIEW_PHRASES: dict[str, str] = {
    "视觉": "原图和局部放大已复核",
    "文档": "原文档和对应位置已复核",
    "音频": "原音频和对应片段已复听",
}
DEFAULT_AUDIT_TOKENS: dict[str, tuple[str, ...]] = {
    "视觉": ("原始分辨率", "局部放大", "转写与答案对照分开"),
    "文档": ("原文档", "页码或段落", "转写与答案对照分开"),
    "音频": ("原音频", "片段复听", "转写与答案对照分开"),
}


@dataclass(frozen=True)
class GradingReportConfig:
    """Parameterized contract for grading-report validation."""

    student: str
    headings: tuple[str, str, str] = ("1、批改依据", "2、作业详情", "3、总结")
    item_fields: tuple[str, ...] = ("问题", "正确答案/订正")
    media_suffixes: Mapping[str, Sequence[str]] = field(
        default_factory=lambda: dict(DEFAULT_MEDIA_SUFFIXES)
    )
    review_phrases: Mapping[str, str] = field(
        default_factory=lambda: dict(DEFAULT_REVIEW_PHRASES)
    )
    audit_tokens: Mapping[str, Sequence[str]] = field(
        default_factory=lambda: dict(DEFAULT_AUDIT_TOKENS)
    )
    content_summary_prefix: str = "内容摘要（非逐字引语）："
    empty_details_marker: str = "未发现错误、部分正确或有疑问的题目"

    def __post_init__(self) -> None:
        if not self.student or not self.student.strip():
            raise ValueError("student 不能为空")
        if len(self.headings) != 3:
            raise ValueError("headings 必须恰好包含 3 个二级章节标题")


ITEM_RE = re.compile(
    r"^- \*\*题序：.+?｜判定：(错误|部分正确|有疑问)\*\*\s*$",
    re.MULTILINE,
)
SUMMARY_COUNT_RE = re.compile(
    r"错误\s*(\d+)\s*题（项）、部分正确\s*(\d+)\s*题（项）、"
    r"有疑问\s*(\d+)\s*题（项）"
)
QUESTION_TYPE_RE = re.compile(
    r"^  - 疑问类型：(视觉不确定|听辨不确定|答案来源缺失|题意多解)[。.]?\s*$",
    re.MULTILINE,
)
STUDENT_WORK_RE = re.compile(r"^  - ([^：\n]*作答)：(.*)$", re.MULTILINE)
UNCERTAIN_MODES = {"视觉不确定": "[无法辨认]", "听辨不确定": "[无法听清]"}
REPHOTO_RE = re.compile(r"补拍|重拍|重新拍|重新扫描|近距离拍")
RERECORD_RE = re.compile(r"补录|重录|重新录音")
MATERIAL_FILE_RE = re.compile(r"`([^`]+\.[a-z0-9]+)`", re.IGNORECASE)
BARE_INTERNAL_Q_RE = re.compile(r"(^|[：:\s｜`（(\[])Q\d{2,3}\b")
EVIDENCE_RE = re.compile(
    r"^  - 证据定位：`(?P<file>[^`\n]+)`"
    r"｜(?P<position>[^｜\n]+)｜(?P<review>[^｜\n]+)"
    r"｜转写方式：(?P<mode>逐字|内容摘要|空白|视觉不确定|听辨不确定)"
    r"｜判定依据：(?P<basis>.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)
DETAILS_HEADING_RE = re.compile(r"^###\s+2\.(\d+)\s+.+$", re.MULTILINE)


def material_kind(
    filename: str,
    media_suffixes: Mapping[str, Sequence[str]] = DEFAULT_MEDIA_SUFFIXES,
) -> str:
    suffix = Path(filename).suffix.lower()
    for kind, suffixes in media_suffixes.items():
        if suffix in suffixes:
            return kind
    raise RuntimeError(f"不支持的批改证据文件类型：{filename}")


def has_bare_internal_q(text: str) -> bool:
    """Return True when text exposes an internal Qxx id as the visible locator."""
    return BARE_INTERNAL_Q_RE.search(text) is not None


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="校验作业批改报告。")
    parser.add_argument("--student", required=True, help="学生称呼，用于核对作答归属与总结称谓")
    parser.add_argument("report", type=Path, help="作业详细批改结果 Markdown")
    return parser.parse_args()


def require_report(path: Path) -> tuple[Path, str]:
    path = path.resolve()
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"报告不存在或为空：{path}")
    return path, path.read_text(encoding="utf-8")


def item_blocks(text: str) -> list[tuple[str, str]]:
    matches = list(ITEM_RE.finditer(text))
    blocks: list[tuple[str, str]] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        next_heading = re.search(r"^#{2,3}\s+", text[match.end() : end], re.MULTILINE)
        if next_heading:
            end = match.end() + next_heading.start()
        blocks.append((match.group(1), text[match.start() : end].rstrip()))
    return blocks


def report_sections(text: str, config: GradingReportConfig) -> tuple[str, str, str]:
    sections = re.split(r"^##[ \t]+(.+?)[ \t]*$", text, flags=re.MULTILINE)
    headings = sections[1::2]
    expected = list(config.headings)
    if headings != expected:
        raise RuntimeError(f"二级章节必须且只能是 {expected}，实际为 {headings}")
    return sections[2], sections[4], sections[6]


def validate_detail_sections(
    details: str,
    blocks: list[tuple[str, str]],
    config: GradingReportConfig,
) -> None:
    headings = list(DETAILS_HEADING_RE.finditer(details))
    numbers = [int(match.group(1)) for match in headings]
    if numbers != list(range(1, len(headings) + 1)):
        raise RuntimeError(f"“作业详情”三级小节编号必须从 2.1 连续递增，实际为 {numbers}")
    if not headings:
        if blocks:
            raise RuntimeError("存在异常题时，“作业详情”必须按实际作业生成 2.x 三级小节")
        if config.empty_details_marker not in details:
            raise RuntimeError("无异常题时，“作业详情”必须写明未发现异常题")
        return

    if ITEM_RE.search(details[: headings[0].start()]):
        raise RuntimeError("异常题条目必须位于所属的 2.x 作业小节内")

    for index, match in enumerate(headings):
        section_end = headings[index + 1].start() if index + 1 < len(headings) else len(details)
        section = details[match.start() : section_end]
        if not ITEM_RE.search(section):
            raise RuntimeError(f"“作业详情”小节 2.{match[1]} 没有异常题条目，全对任务不得生成空小节")


def validate_media_audits(
    basis: str,
    material_files: set[str],
    config: GradingReportConfig,
) -> None:
    for kind in sorted({material_kind(filename, config.media_suffixes) for filename in material_files}):
        matches = re.findall(rf"^- {re.escape(kind)}核验：(.+)$", basis, re.MULTILINE)
        if len(matches) != 1:
            raise RuntimeError(f"批改依据必须有且只有一条“- {kind}核验：”记录")
        missing = [token for token in config.audit_tokens[kind] if token not in matches[0]]
        if missing:
            raise RuntimeError(f"{kind}核验记录缺少：{missing}")


def validate_material_answer_pairs(basis: str, config: GradingReportConfig) -> set[str]:
    if "- 已检查材料：" in basis or "- 标准答案：" in basis:
        raise RuntimeError("批改依据不得分开汇总“已检查材料”和“标准答案”")
    if "- 已检查材料与对应答案：" in basis:
        raise RuntimeError("批改依据必须按标准答案归类，不再使用“已检查材料与对应答案”旧格式")
    if "- 已检查材料按标准答案归类：" not in basis:
        raise RuntimeError("批改依据缺少“- 已检查材料按标准答案归类：”")

    group_matches = list(re.finditer(r"^- 答案组\s+[^：:]+[：:].+$", basis, re.MULTILINE))
    if not group_matches:
        raise RuntimeError("批改依据必须按“答案组”归类列出标准答案和材料")

    material_files: set[str] = set()
    material_index = 0
    for group_index, group_match in enumerate(group_matches, start=1):
        group_end = (
            group_matches[group_index].start()
            if group_index < len(group_matches)
            else len(basis)
        )
        group_block = basis[group_match.start() : group_end]
        group_name = group_match.group(0).lstrip("- ").strip()

        common_answer_lines = re.findall(
            r"^  - 共用答案/判定依据：(.+)$", group_block, re.MULTILINE
        )
        if len(common_answer_lines) != 1 or not common_answer_lines[0].strip():
            raise RuntimeError(
                f"{group_name} 必须且只能有一个非空的“共用答案/判定依据”"
            )

        material_matches = list(re.finditer(r"^  - 材料：.+$", group_block, re.MULTILINE))
        if not material_matches:
            raise RuntimeError(f"{group_name} 没有逐文件“材料”条目")

        for index, match in enumerate(material_matches):
            material_index += 1
            end = (
                material_matches[index + 1].start()
                if index + 1 < len(material_matches)
                else len(group_block)
            )
            block_lines = [
                line for line in group_block[match.start() : end].splitlines() if line.strip()
            ]
            files = MATERIAL_FILE_RE.findall(block_lines[0])
            if len(files) != 1:
                raise RuntimeError(
                    f"第 {material_index} 条材料必须且只能列一个图片、文档或音频文件，实际为 {files}"
                )
            material_file = files[0]
            material_kind(material_file, config.media_suffixes)
            material_files.add(material_file)
            if len(block_lines) < 2 or not block_lines[1].startswith("    - 标准答案/判定依据："):
                raise RuntimeError(
                    f"第 {material_index} 条材料后必须立即跟“标准答案/判定依据”"
                )
            answer_lines = [
                line for line in block_lines if line.startswith("    - 标准答案/判定依据：")
            ]
            if len(answer_lines) != 1 or not answer_lines[0].split("：", 1)[1].strip():
                raise RuntimeError(
                    f"第 {material_index} 条材料必须且只能有一个非空的“标准答案/判定依据”"
                )
    return material_files


def student_response(block: str, number: int, config: GradingReportConfig) -> str:
    student = config.student
    correction_re = re.compile(rf"题面：(.+?)(?<![A-Za-z]){re.escape(student)} 订正：(.+)")
    answers = STUDENT_WORK_RE.findall(block)
    if len(answers) != 1 or not answers[0][1].strip():
        raise RuntimeError(f"第 {number} 个异常项的作答字段应恰好出现一次且非空")
    field, value = answers[0]
    if field != f"{student} 作答":
        raise RuntimeError(f"第 {number} 个异常项须明确使用“{student} 作答”")
    answer = value.strip()
    if re.search(r"易错字|改错|订正", block.splitlines()[0]) or "题面：" in answer or "订正：" in answer:
        correction = correction_re.fullmatch(answer)
        if (
            not correction
            or answer.count("订正：") != 1
            or not correction[1].strip(" 。；")
            or not correction[2].strip()
        ):
            raise RuntimeError(f"第 {number} 个订正/改错异常项须分开写“题面：”和“{student} 订正：”")
        answer = correction[2].strip()
    return answer


def validate_items(
    blocks: list[tuple[str, str]],
    material_files: set[str],
    config: GradingReportConfig,
) -> dict[str, int]:
    student = config.student
    counts = {"错误": 0, "部分正确": 0, "有疑问": 0}
    seen_positions: set[tuple[str, str]] = set()
    for number, (judgement, block) in enumerate(blocks, start=1):
        counts[judgement] += 1
        answer = student_response(block, number, config)
        fields = {}
        for field in config.item_fields:
            values = re.findall(rf"^  - {re.escape(field)}：(.*)$", block, re.MULTILINE)
            if len(values) != 1 or not values[0].strip():
                raise RuntimeError(
                    f"第 {number} 个异常项的“{field}”字段应恰好出现一次且非空，实际为 {len(values)}"
                )
            fields[field] = values[0]

        evidence_matches = list(EVIDENCE_RE.finditer(block))
        evidence_lines = re.findall(r"^  - 证据定位：", block, re.MULTILINE)
        if len(evidence_matches) != 1 or len(evidence_lines) != 1:
            raise RuntimeError(
                f"第 {number} 个异常项必须有且只有一条格式完整的“证据定位”，"
                f"实际为 {len(evidence_matches)}"
            )
        evidence = evidence_matches[0]
        evidence_file = evidence.group("file")
        if evidence_file not in material_files:
            raise RuntimeError(
                f"第 {number} 个异常项的证据文件 {evidence_file} 未列入批改依据材料"
            )
        if not evidence.group("position").strip():
            raise RuntimeError(f"第 {number} 个异常项的证据定位缺少原题序或页内位置")
        kind = material_kind(evidence_file, config.media_suffixes)
        locator = (evidence_file, evidence.group("position").strip())
        if locator in seen_positions:
            raise RuntimeError(f"第 {number} 个异常项重复记录同一证据位置，应合并错点而非重复计题")
        seen_positions.add(locator)
        if evidence.group("review") != config.review_phrases[kind]:
            raise RuntimeError(f"第 {number} 个异常项须使用{kind}复核声明：{config.review_phrases[kind]}")
        position = evidence.group("position")
        if kind == "文档" and not re.search(r"第\s*\d+\s*(?:页|段)|\bP\s*\d+\b", position, re.IGNORECASE):
            raise RuntimeError(f"第 {number} 个文档异常项须定位到第 N 页或第 N 段")
        if kind == "音频" and not re.search(r"(?<![\d:])\d{2,}:[0-5]\d(?![\d:])", position):
            raise RuntimeError(f"第 {number} 个音频异常项须包含 mm:ss 时间点或片段")

        heading = block.splitlines()[0]
        if has_bare_internal_q(heading) or has_bare_internal_q(evidence.group("position")):
            raise RuntimeError(
                f"第 {number} 个异常项的题序和证据定位必须使用"
                "孩子 PDF/照片可见题序，不能使用答案内部 Qxx 编号"
            )

        mode = evidence.group("mode")
        if kind == "音频" and mode in {"空白", "视觉不确定"}:
            raise RuntimeError(f"第 {number} 个音频异常项不能使用{mode}转写方式")
        if kind != "音频" and mode == "听辨不确定":
            raise RuntimeError(f"第 {number} 个非音频异常项不能使用听辨不确定转写方式")
        if (mode == "空白") != (answer in {"空白", "空白。"}):
            raise RuntimeError(f"第 {number} 个异常项的空白转写方式与 {student} 作答不一致")
        # 无法辨认或听清的片段仍可带有摘要说明，疑问标记必须保留。
        if mode not in UNCERTAIN_MODES and (mode == "内容摘要") != answer.startswith(config.content_summary_prefix):
            raise RuntimeError(f"第 {number} 个异常项的转写方式与 {student} 作答的内容摘要前缀不一致")
        for uncertain_mode, marker in UNCERTAIN_MODES.items():
            if (mode == uncertain_mode) != (marker in answer):
                raise RuntimeError(
                    f"第 {number} 个异常项的转写方式“{mode}”与 {student} 作答的“{marker}”标记不一致"
                )

        basis = evidence.group("basis")
        if "开放题题面完成度" in basis:
            raise RuntimeError(
                f"第 {number} 个开放题不得只按题面完成度判定，"
                "须写明原著、教材或其他权威来源的实质性核查依据"
            )
        if "开放题" in basis:
            correction = fields["正确答案/订正"]
            if not re.search(r"没有唯一答案|无唯一答案", correction):
                raise RuntimeError(
                    f"第 {number} 个开放题异常项必须明确“开放题没有唯一答案”"
                )
            if re.search(r"例如|可写为|参考答案", correction):
                raise RuntimeError(
                    f"第 {number} 个开放题没有独立答案，不得提供模型生成的示例答案"
                )

        question_types = QUESTION_TYPE_RE.findall(block)
        question_lines = re.findall(r"^  - 疑问类型：", block, re.MULTILINE)
        if len(question_lines) != len(question_types):
            raise RuntimeError(f"第 {number} 个异常项的疑问类型格式不合法")
        if judgement != "有疑问":
            if question_types:
                raise RuntimeError(f"第 {number} 个异常项不是“有疑问”，不应填写疑问类型")
            if mode in UNCERTAIN_MODES:
                raise RuntimeError(f"第 {number} 个异常项含无法辨认或无法听清标记，必须判为“有疑问”")
            if REPHOTO_RE.search(block):
                raise RuntimeError(f"第 {number} 个异常项未通过视觉疑问门槛，不得要求补拍")
            if RERECORD_RE.search(block):
                raise RuntimeError(f"第 {number} 个异常项未通过听辨疑问门槛，不得要求补录")
            continue

        if len(question_types) != 1:
            raise RuntimeError(f"第 {number} 个“有疑问”项必须填写且只填写一个“疑问类型”")
        question_type = question_types[0]
        if question_type in UNCERTAIN_MODES or mode in UNCERTAIN_MODES:
            if question_type != mode:
                raise RuntimeError(f"第 {number} 个疑问项的证据类型或转写方式不一致")
        if question_type == "视觉不确定":
            review_reason = "已查看原图和局部放大后" if kind == "视觉" else "已查看原文档对应位置并放大后"
            if review_reason not in block:
                raise RuntimeError(
                    f"第 {number} 个视觉疑问项必须说明“{review_reason}”仍无法辨认的原因"
                )
        elif question_type == "听辨不确定":
            if "已复听原音频对应片段后" not in block:
                raise RuntimeError(f"第 {number} 个听辨疑问项必须说明“已复听原音频对应片段后”仍无法听清的原因")
        if question_type != "视觉不确定" and REPHOTO_RE.search(block):
            raise RuntimeError(f"第 {number} 个疑问属于“{question_type}”，不得要求用户补拍作业照片")
        if question_type != "听辨不确定" and RERECORD_RE.search(block):
            raise RuntimeError(f"第 {number} 个疑问属于“{question_type}”，不得要求用户补录")
    return counts


def validate_summary(summary: str, counts: dict[str, int], config: GradingReportConfig) -> None:
    student = config.student
    if not re.search(rf"^[ \t]*(?:\*\*)?{re.escape(student)}(?:\*\*)?(?=[，,！!：:\s])", summary, re.MULTILINE):
        raise RuntimeError(f"总结须向 {student} 本人反馈")
    if has_bare_internal_q(summary):
        raise RuntimeError("总结订正或补交清单必须使用可见题序，不能使用答案内部 Qxx 编号")
    matches = list(SUMMARY_COUNT_RE.finditer(summary))
    if len(matches) != 1:
        raise RuntimeError("总结必须有且只有一句“错误/部分正确/有疑问”的标准计数句")
    match = matches[0]
    summary_counts = {
        "错误": int(match.group(1)),
        "部分正确": int(match.group(2)),
        "有疑问": int(match.group(3)),
    }
    if summary_counts != counts:
        raise RuntimeError(f"总结计数 {summary_counts} 与作业详情计数 {counts} 不一致")


def validate_report_text(text: str, config: GradingReportConfig) -> dict[str, int]:
    basis, details, summary = report_sections(text, config)
    material_files = validate_material_answer_pairs(basis, config)
    validate_media_audits(basis, material_files, config)
    blocks = item_blocks(details)
    if len(blocks) != len(ITEM_RE.findall(text)):
        raise RuntimeError(f"异常题条目只能位于“{config.headings[1]}”")
    if len(re.findall(r"^- (?:\*\*)?题序：", details, re.MULTILINE)) != len(blocks):
        raise RuntimeError("作业详情含格式不完整或非异常判定的题目条目")
    validate_detail_sections(details, blocks, config)
    if "判定：正确" in text:
        raise RuntimeError("最终报告不得展示判定为“正确”的题目")
    counts = validate_items(blocks, material_files, config)
    validate_summary(summary, counts, config)
    return counts


def main() -> None:
    args = parse_args()
    path, text = require_report(args.report)
    counts = validate_report_text(text, GradingReportConfig(student=args.student))
    print(
        f"REPORT OK: {path} "
        f"(错误 {counts['错误']}，部分正确 {counts['部分正确']}，有疑问 {counts['有疑问']})"
    )


if __name__ == "__main__":
    main()
