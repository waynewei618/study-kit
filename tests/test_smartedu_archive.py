"""Offline tests for parameterized SmartEdu textbook archiving."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import patch

import fitz
import pytest

from study_kit import archive_smartedu_textbooks as archive


def catalog_item(
    subject: str = "英语",
    version: str = "沪教版",
    grade: str = "七年级",
    volume: str = "上册",
    stage: str = "初中（五•四学制）",
    year: int = 2026,
    title: str | None = None,
) -> dict:
    tags = {
        "zxxxd": stage,
        "zxxxk": subject,
        "zxxnj": grade,
        "zxxcc": volume,
        "zxxbb": version,
        "bknd": f"{year}年度",
    }
    return {
        "id": f"00000000-0000-0000-0000-{year:012}",
        "global_title": {"zh-CN": title or f"{subject}{grade}{volume}"},
        "resource_type_code": "assets_document",
        "custom_properties": {"format": "pdf"},
        "tag_list": [{"tag_dimension_id": k, "tag_name": v} for k, v in tags.items()],
    }


def test_only_shanghai_student_pdfs() -> None:
    primary = catalog_item("语文", "统编版", "一年级", stage="小学（五·四学制）")
    record = archive.make_record(primary, 7)
    assert record is not None
    assert record["relative_path"] == "小学/一年级/语文一年级上册.pdf"
    assert record["school_system"] == "五四学制"
    assert record["dataset_version"] == 7
    for item in (
        catalog_item(stage="初中"),
        catalog_item(stage="小学", grade="三年级"),
        catalog_item(stage="高中"),
        catalog_item(grade="五年级"),
        catalog_item(stage="小学（五·四学制）", grade="六年级"),
        catalog_item(version="鲁科版"),
        catalog_item("数学", "青岛版"),
        catalog_item("化学", "人教版"),
        catalog_item("英语", "沪科技版"),
        catalog_item(title="盲校义务教育实验教科书"),
        catalog_item(title="教师用书"),
        dict(primary, resource_type_code="thematic_course"),
        dict(primary, custom_properties={"format": "html"}),
    ):
        assert archive.make_record(item, 7) is None


def test_history_follows_shanghai_grades() -> None:
    for series, volumes, grades in (("中国历史", "一二三四", "七七八八"), ("世界历史", "一二", "九九")):
        for number, grade in zip(volumes, grades, strict=True):
            volume = f"第{number}册"
            record = archive.make_record(catalog_item("历史", "统编版", series, volume), 1)
            assert record is not None
            assert record["relative_path"] == f"初中/{grade}年级/{series}{volume}.pdf"
    assert archive.make_record(catalog_item("历史", "统编版", "世界历史", "第三册"), 1) is None


def test_subjects_do_not_overwrite_each_other() -> None:
    cases = (
        ("地理", "中华中图版", "六年级", "上册", "地理六年级上册"),
        ("地理图册", "配套中图中华地图版", "六年级", "上册", "地理图册六年级上册"),
        ("化学", "沪科技版", "八年级", "全一册", "化学八年级全一册"),
        ("艺术·舞蹈/影视/戏剧", "沪教版", "八年级", "上册", "舞蹈八年级上册"),
        ("艺术·舞蹈/影视/戏剧", "沪教版", "八年级", "上册", "影视八年级上册"),
        ("艺术·舞蹈/影视/戏剧", "沪教版", "九年级", "戏剧上册", "戏剧九年级上册"),
    )
    for subject, version, grade, volume, name in cases:
        record = archive.make_record(catalog_item(subject, version, grade, volume, title=name), 1)
        assert record is not None
        assert record["relative_path"] == f"初中/{grade}/{name}.pdf"


def test_newest_edition_and_single_id_rejection(tmp_path: Path) -> None:
    current = dict(catalog_item(), update_time="2026-08-01")
    earlier = dict(catalog_item(), update_time="2026-07-01", id="earlier")
    old = dict(catalog_item(year=2025), update_time="2026-12-01")
    data = [{"urls": "part1,part2", "module_version": 5}, [current], [earlier, old]]
    with patch.object(archive, "fetch_with_retry", side_effect=data):
        records = archive.fetch_catalog()
    assert list(records) == ["初中/七年级/英语七年级上册.pdf"]
    assert next(iter(records.values()))["content_id"] == current["id"]
    with (
        patch.object(archive, "fetch_catalog", return_value=records),
        patch.object(archive, "download_file") as download,
    ):
        for invalid_id in (old["id"], "out-of-scope"):
            with pytest.raises(ValueError, match="不在上海五四制"):
                archive.run(tmp_path / "lib", tmp_path / "work", content_id=invalid_id)
        download.assert_not_called()


def test_original_pdf_only() -> None:
    thumb = {"ti_file_flag": "thumbnail", "ti_format": "pdf", "ti_storage": "preview"}
    source = {"ti_file_flag": "source", "ti_format": "pdf", "ti_storage": "original", "ti_size": 12}
    with pytest.raises(ValueError):
        archive.extract_source({"ti_items": [thumb]}, "test")
    result = archive.extract_source({"ti_items": [thumb, source]}, "test")
    assert result["urls"] == ["original"]
    assert result["expected_size"] == 12


def test_single_and_batch_share_tracking_and_only_replace_on_success(tmp_path: Path) -> None:
    with fitz.open() as doc:
        doc.new_page()
        pdf = doc.tobytes()
    record = archive.make_record(catalog_item(), 1)
    assert record is not None
    path = record["relative_path"]
    source = {
        "ti_format": "pdf",
        "ti_file_flag": "source",
        "ti_storage": "pdf",
        "ti_size": len(pdf),
        "ti_md5": hashlib.md5(pdf).hexdigest(),
    }
    output = tmp_path / "library"
    work = tmp_path / "work"
    tracking = output / archive.TRACKING_FILENAME
    dest = output / path

    with (
        patch.object(archive, "fetch_catalog", return_value={path: record}),
        patch.object(archive, "fetch_with_retry", return_value={"ti_items": [source]}),
        patch.object(
            archive, "download_file", side_effect=lambda urls, part: part.write_bytes(pdf)
        ) as download,
    ):
        assert archive.run(output, work, content_id=record["content_id"]) == 0
        assert dest.read_bytes() == pdf
        saved = archive.read_tracking(tracking)[path]
        assert saved["pages"] == 1
        assert saved["sha256"] == hashlib.sha256(pdf).hexdigest()
        assert archive.run(output, work) == 0
        download.assert_called_once()
        dest.write_bytes(b"x" * len(pdf))
        assert archive.run(output, work) == 0
        assert download.call_count == 2
        assert dest.read_bytes() == pdf
        record["year"] += 1
        download.side_effect = lambda urls, part: part.write_bytes(pdf[:-10])
        assert archive.run(output, work) == 1
        assert archive.read_tracking(tracking)[path] == saved
        assert dest.read_bytes() == pdf
        assert {p for p in output.rglob("*") if p.is_file()} == {dest, tracking}
        with pytest.raises(ValueError, match="MD5"):
            archive.verify_pdf(dest, None, "0" * 32)
        dest.write_bytes(pdf[:-10])
        with pytest.raises(ValueError, match="结束标记"):
            archive.verify_pdf(dest, None, "")
