#!/usr/bin/env python3
"""将图片聚合为一个适用于 A4 打印的高清 PDF 文件。"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

DEFAULT_CHINESE_FONT_PATH = Path("/usr/share/fonts/truetype/arphic/uming.ttc")
FALLBACK_CID_FONT = "STSong-Light"


def natural_sort_key(path: Path) -> list[int | str]:
    """支持文件名中数字的自然排序。"""
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", path.name)]


def detect_black_borders(im: Image.Image, threshold: int = 25, border_ratio: float = 0.98) -> tuple[int, int, int, int]:
    """智能检测手机截图或相册查看时留下的纯黑/近黑留白及手势条，返回裁切框 (x0, y0, x1, y1)。"""
    arr = np.array(im.convert("RGB"))
    h, w, _ = arr.shape
    is_black_pixel = (arr < threshold).all(axis=2)
    black_row = is_black_pixel.mean(axis=1) > border_ratio
    black_col = is_black_pixel.mean(axis=0) > border_ratio

    y0 = 0
    while y0 < h and (black_row[y0] or arr[y0].mean() < 10):
        y0 += 1
    y1 = h
    while y1 > y0 and (black_row[y1 - 1] or arr[y1 - 1].mean() < 30):
        y1 -= 1
    x0 = 0
    while x0 < w and (black_col[x0] or arr[:, x0].mean() < 10):
        x0 += 1
    x1 = w
    while x1 > x0 and (black_col[x1 - 1] or arr[:, x1 - 1].mean() < 30):
        x1 -= 1

    # 安全检查：若裁切丢失面积超过 80%，或坐标异常，则保留原图
    if (x1 - x0) * (y1 - y0) < 0.2 * w * h or x1 <= x0 or y1 <= y0:
        return 0, 0, w, h
    return x0, y0, x1, y1


def find_images(input_dir: Path) -> list[Path]:
    """扫描目录下的所有图片文件，支持有扩展名与无扩展名格式。"""
    if not input_dir.is_dir():
        raise FileNotFoundError(f"目录不存在：{input_dir}")
    images: list[Path] = []
    for path in input_dir.iterdir():
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() == ".pdf":
            continue
        try:
            with Image.open(path) as im:
                im.verify()
            images.append(path)
        except Exception:
            continue
    return sorted(images, key=natural_sort_key)


def register_footer_font(font_path: Path | None = None) -> str:
    """Register the ReportLab footer font and return its name for drawing."""
    candidate = font_path if font_path is not None else DEFAULT_CHINESE_FONT_PATH
    if candidate.is_file():
        pdfmetrics.registerFont(TTFont("PrintChinese", str(candidate), subfontIndex=0))
        return "PrintChinese"
    if FALLBACK_CID_FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(UnicodeCIDFont(FALLBACK_CID_FONT))
    return FALLBACK_CID_FONT


def draw_page_footer(
    pdf: canvas.Canvas,
    page_width: float,
    filename: str,
    page_number: int,
    total_pages: int,
    *,
    font_name: str,
) -> None:
    """Draw the centered print footer on the current ReportLab page."""
    pdf.saveState()
    pdf.setFont(font_name, 8)
    pdf.setFillColorRGB(0.2, 0.2, 0.2)
    pdf.drawCentredString(page_width / 2, 0.9 * cm, f"{filename} | 第 {page_number} 页 / 共 {total_pages} 页")
    pdf.restoreState()


def build_image_pdf(
    images: list[Path],
    output_pdf: Path,
    *,
    title: str | None = None,
    auto_crop: bool = True,
    margin_x_cm: float = 1.2,
    margin_top_cm: float = 1.5,
    margin_bottom_cm: float = 1.6,
    font_path: Path | None = None,
) -> int:
    """将给定的图片列表逐页排入 A4 PDF 中，保持完整分辨率与自然比例。"""
    if not images:
        raise ValueError("未找到任何图片文件")

    font_name = register_footer_font(font_path)

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf = canvas.Canvas(str(output_pdf), pagesize=A4)
    if title:
        pdf.setTitle(title)

    total_pages = len(images)
    for page_number, path in enumerate(images, start=1):
        with Image.open(path) as original:
            image = ImageOps.exif_transpose(original)
            if auto_crop:
                box = detect_black_borders(image)
                image = image.crop(box)
            image = image.convert("RGB")
            w_px, h_px = image.size

        page_width, page_height = A4 if w_px <= h_px else A4[::-1]
        pdf.setPageSize((page_width, page_height))
        max_w = page_width - 2 * margin_x_cm * cm
        max_h = page_height - (margin_top_cm + margin_bottom_cm) * cm
        if min(margin_x_cm, margin_bottom_cm, margin_top_cm) < 0 or min(max_w, max_h) <= 0:
            raise ValueError("图片边距超出可打印范围")
        scale = min(max_w / w_px, max_h / h_px)
        width = w_px * scale
        height = h_px * scale

        dpi = w_px / (width / 72)
        print(f"[{page_number}/{total_pages}] {path.name}: {w_px} × {h_px} px | "
              f"{width / cm:.1f} × {height / cm:.1f} cm | {dpi:.0f} dpi（实际打印）")

        x = (page_width - width) / 2
        y = margin_bottom_cm * cm + (max_h - height) / 2

        pdf.drawImage(
            ImageReader(image),
            x,
            y,
            width=width,
            height=height,
        )

        draw_page_footer(pdf, page_width, output_pdf.name, page_number, total_pages, font_name=font_name)
        pdf.showPage()

    pdf.save()
    return total_pages
