"""Offline tests for image PDF aggregation using tmp_path."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image
from pypdf import PdfReader
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

from study_kit import (
    build_image_pdf,
    detect_black_borders,
    draw_page_footer,
    find_images,
    natural_sort_key,
    register_footer_font,
)


def test_natural_sort_key() -> None:
    names = ["10.jpg", "1.png", "2.jpg", "20.png"]
    sorted_names = sorted(names, key=lambda n: natural_sort_key(Path(n)))
    assert sorted_names == ["1.png", "2.jpg", "10.jpg", "20.png"]


def test_detect_black_borders() -> None:
    im = Image.new("RGB", (200, 300), "black")
    content = Image.new("RGB", (180, 200), "white")
    im.paste(content, (10, 50))
    assert detect_black_borders(im) == (10, 50, 190, 250)


def test_find_images_skips_hidden_pdf_and_non_image(tmp_path: Path) -> None:
    Image.new("RGB", (60, 80), "white").save(tmp_path / "10.png")
    Image.new("RGB", (60, 80), "white").save(tmp_path / "2", format="JPEG")
    (tmp_path / ".hidden.png").write_bytes(b"ignore")
    (tmp_path / "doc.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "notes.txt").write_text("not an image", encoding="utf-8")
    assert [p.name for p in find_images(tmp_path)] == ["2", "10.png"]


def test_build_image_pdf_creates_valid_pdf_with_footer(tmp_path: Path) -> None:
    img1 = tmp_path / "1.png"
    img2 = tmp_path / "2"  # image without extension
    Image.new("RGB", (300, 400), "red").save(img1)
    Image.new("RGB", (400, 300), "blue").save(img2, format="JPEG")

    output_pdf = tmp_path / "out.pdf"
    pages = build_image_pdf([img1, img2], output_pdf, title="Test Album")
    assert pages == 2
    assert output_pdf.exists()

    reader = PdfReader(output_pdf)
    assert len(reader.pages) == 2
    assert reader.pages[0].mediabox.width < reader.pages[0].mediabox.height
    assert reader.pages[1].mediabox.width > reader.pages[1].mediabox.height
    assert "out.pdf | 第 1 页 / 共 2 页" in reader.pages[0].extract_text()
    assert "out.pdf | 第 2 页 / 共 2 页" in reader.pages[1].extract_text()


def test_build_image_pdf_falls_back_to_cid_font_when_ttf_missing(tmp_path: Path) -> None:
    img = tmp_path / "1.png"
    Image.new("RGB", (300, 400), "white").save(img)
    output_pdf = tmp_path / "fallback.pdf"
    pages = build_image_pdf(
        [img],
        output_pdf,
        font_path=tmp_path / "missing.ttf",
    )
    assert pages == 1
    text = PdfReader(output_pdf).pages[0].extract_text()
    assert "fallback.pdf | 第 1 页 / 共 1 页" in text


def test_public_reportlab_helpers_draw_footer(tmp_path: Path) -> None:
    output = tmp_path / "report.pdf"
    pdf = Canvas(str(output), pagesize=A4)
    font = register_footer_font(tmp_path / "missing.ttf")
    draw_page_footer(pdf, A4[0], output.name, 2, 3, font_name=font)
    pdf.save()
    assert "report.pdf | 第 2 页 / 共 3 页" in PdfReader(output).pages[0].extract_text()


def test_build_image_pdf_rejects_empty_or_invalid_margins(tmp_path: Path) -> None:
    output_pdf = tmp_path / "bad.pdf"
    with pytest.raises(ValueError, match="未找到任何图片"):
        build_image_pdf([], output_pdf)
    img = tmp_path / "1.png"
    Image.new("RGB", (100, 100), "white").save(img)
    with pytest.raises(ValueError, match="边距"):
        build_image_pdf([img], output_pdf, margin_x_cm=20.0)
