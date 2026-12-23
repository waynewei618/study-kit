"""三种排版方式共用构建、验收和成组发布。仅操作待发布目录。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

import fitz

from .build_image_pdf import build_image_pdf, find_images
from .fonts import RARE_HAN_FONT_FILENAME, rare_han_font_bytes
from .print_validation_common import markdown_title, pdf_page_bodies, pdf_text
from .render_docx_print import DEFAULT_DOCX_FONT, FRACTION_RE, DocxFontConfig, render_markdown
from .validate_print_material import (
    DEFAULT_A4_POINTS,
    DEFAULT_A4_TOLERANCE,
    DEFAULT_MATERIAL_PROFILES,
    MarkdownExtraChecker,
    check_docx,
    check_markdown_pair,
    check_pdf,
)

TexBuilder = Callable[[Path, Path, Path], None]


@dataclass(frozen=True)
class RenderKindSpec:
    """Configuration for one printable material rendering kind."""

    renderer: str  # "word" | "tex" | "image"
    paired: bool = False
    passes: int = 3
    tex_builder: TexBuilder | None = None


DEFAULT_RENDER_KINDS: dict[str, RenderKindSpec] = {
    "handout": RenderKindSpec(renderer="word", paired=True),
    "document": RenderKindSpec(renderer="word", paired=False),
    "tex": RenderKindSpec(renderer="tex", passes=3),
    "image": RenderKindSpec(renderer="image"),
}


@dataclass(frozen=True)
class PrintLayoutConfig:
    """Layout and validation settings passed into ``render_material``."""

    a4_points: tuple[float, float] = DEFAULT_A4_POINTS
    tolerance: float = DEFAULT_A4_TOLERANCE
    profiles: Mapping[str, str] = field(default_factory=lambda: dict(DEFAULT_MATERIAL_PROFILES))
    max_pages: Mapping[str, int | None] = field(default_factory=dict)
    kinds: Mapping[str, RenderKindSpec] = field(default_factory=lambda: dict(DEFAULT_RENDER_KINDS))
    ignored_terms: tuple[str, ...] = ()
    label_pattern: str = r"\\newlabel\{book(\d+)\}\{\{[^}]*\}\{(\d+)\}"
    profile_fonts: Mapping[str, DocxFontConfig] = field(default_factory=dict)


DEFAULT_LAYOUT_CONFIG = PrintLayoutConfig()


def libreoffice_environment(temp: Path) -> dict[str, str]:
    """Expose the packaged rare-Han font subset to LibreOffice via fontconfig."""
    font_data = rare_han_font_bytes()
    font_dir = temp / "fonts"
    font_cache = temp / "font-cache"
    font_dir.mkdir(parents=True, exist_ok=True)
    font_cache.mkdir(parents=True, exist_ok=True)
    (font_dir / RARE_HAN_FONT_FILENAME).write_bytes(font_data)
    config = temp / "fonts.conf"
    config.write_text(
        '<?xml version="1.0"?>\n'
        '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
        "<fontconfig>\n"
        '  <include ignore_missing="yes">/etc/fonts/fonts.conf</include>\n'
        f"  <dir>{escape(str(font_dir))}</dir>\n"
        f"  <cachedir>{escape(str(font_cache))}</cachedir>\n"
        "</fontconfig>\n",
        encoding="utf-8",
    )
    environment = os.environ.copy()
    environment["FONTCONFIG_FILE"] = str(config)
    return environment


def check_delivery_directory(delivery_dir: Path) -> None:
    stray = sorted(
        path.name
        for path in delivery_dir.iterdir()
        if path.is_file() and path.suffix.lower() != ".pdf"
    )
    if stray:
        raise RuntimeError(
            f"print delivery directory may contain only PDF files: {delivery_dir}: {stray}"
        )


def printable_math(text: str) -> str:
    """把报告中的常用行内关系式转成打印稿，复杂公式交给核对稿处理。"""
    commands = {
        "times": "×",
        "div": "÷",
        "ne": "≠",
        "neq": "≠",
        "ge": "≥",
        "geq": "≥",
        "le": "≤",
        "leq": "≤",
        "cdot": "·",
        "pi": "π",
        "pm": "±",
    }
    term = r"(\{(?:[^{}]|\^\{[^{}]+\})+\}|[0-9a-zA-Zπ])"

    def fraction(match):
        a, b = [v[1:-1] if v.startswith("{") else v for v in match.groups()]
        token = f"{a}/{b}"
        if not FRACTION_RE.fullmatch(token):
            token = f"({a})/({b})"
        return f"`{token}`"

    def expression(match):
        value = re.sub(r"\\([a-zA-Z]+)", lambda m: commands.get(m[1], m[0]), match[1])
        value = re.sub(r"\\frac\s*" + term + r"\s*" + term, fraction, value)
        if "\\" in value or re.search(r"[{}]", re.sub(r"\^\{[^{}]+\}", "", value)):
            raise ValueError("报告含未支持的公式，请提供可打印的学科核对稿 answers")
        return value

    return re.sub(r"\$([^$\n]+)\$", expression, text)


def publish(files: dict[Path, Path], temp: Path) -> None:
    """同一文件系统中整组发布。任一替换失败时还原已经替换的文件。"""
    backups: dict[Path, Path | None] = {}
    try:
        for target, staged in files.items():
            target.parent.mkdir(parents=True, exist_ok=True)
            backup = None
            if target.exists():
                backup = temp / f"previous-{len(backups)}"
                shutil.copy2(target, backup)
            staged.replace(target)
            backups[target] = backup
    except BaseException:
        for target, backup in reversed(backups.items()):
            if backup is None:
                target.unlink(missing_ok=True)
            else:
                backup.replace(target)
        raise


def compile_xelatex(
    source: Path,
    pdf: Path,
    passes: int = 3,
    *,
    label_pattern: str = DEFAULT_LAYOUT_CONFIG.label_pattern,
) -> dict[str, str]:
    """独立编译，使用最后一轮日志验收并提取交叉引用页码。"""
    pdf.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=pdf.parent) as tmp:
        out = Path(tmp)
        for _ in range(passes):
            run = subprocess.run(
                [
                    "xelatex",
                    "-no-shell-escape",
                    "-interaction=nonstopmode",
                    "-halt-on-error",
                    f"-output-directory={out.resolve()}",
                    "./" + source.name,
                ],
                cwd=source.parent,
                capture_output=True,
                text=True,
                errors="replace",
            )
            if run.returncode:
                raise RuntimeError("XeLaTeX 编译失败\n" + run.stdout[-2000:])
        log = (out / (source.stem + ".log")).read_text(errors="replace")
        issues = [
            line
            for line in log.splitlines()
            if re.search(
                r"Overfull|Underfull|Missing character|\?\?|Fatal|Error|Warning: Reference .*undefined",
                line,
            )
        ]
        if issues:
            raise RuntimeError(f"XeLaTeX 排版异常 {issues[:5]}")
        aux = (out / (source.stem + ".aux")).read_text(errors="replace")
        refs = dict(re.findall(label_pattern, aux))
        (out / (source.stem + ".pdf")).replace(pdf)
    return refs


def inspect_pdf(
    pdf: Path,
    renderer: str,
    *,
    a4_points: tuple[float, float] = DEFAULT_A4_POINTS,
    tolerance: float = DEFAULT_A4_TOLERANCE,
) -> int:
    with fitz.open(pdf) as doc:
        if not doc.page_count:
            raise ValueError("PDF 没有页面")
        bodies = pdf_page_bodies(pdf_text(pdf), pdf.name, len(doc))
        for i, page in enumerate(doc):
            rect = page.rect
            sizes = sorted([rect.width, rect.height])
            if any(abs(a - b) > tolerance for a, b in zip(sizes, a4_points)):
                raise ValueError(f"第 {i + 1} 页尺寸不是 A4")
            if renderer == "tex" and (rect.width > rect.height or "??" in bodies[i]):
                raise ValueError(f"第 {i + 1} 页方向或交叉引用异常")
            if renderer == "image":
                images = page.get_image_info()
                if len(images) != 1 or not rect.contains(fitz.Rect(images[0]["bbox"])):
                    raise ValueError(f"第 {i + 1} 页缺图或越界")
            elif not bodies[i] and not page.get_images():
                raise ValueError(f"第 {i + 1} 页是空白页")
        return len(doc)


def render_material(
    kind: str,
    source: Path,
    pdf: Path,
    *,
    material_type: str = "general",
    answer: Path | None = None,
    image_options: dict | None = None,
    layout: PrintLayoutConfig | None = None,
    tex_builder: TexBuilder | None = None,
    content_type: str | None = None,
    reference_only: bool = False,
    extra_checker: MarkdownExtraChecker | None = None,
    forbidden_glyphs: Mapping[str, str] | None = None,
) -> int:
    """pdf 位于任务暂存区。中间源和同名核对稿由调用方一并发布。"""
    cfg = layout or DEFAULT_LAYOUT_CONFIG
    if kind not in cfg.kinds:
        raise ValueError(f"未知材料类型 {kind}")
    spec = cfg.kinds[kind]
    renderer = spec.renderer
    pdf.parent.mkdir(parents=True, exist_ok=True)
    if renderer == "word":
        if material_type not in cfg.profiles:
            raise ValueError(f"未知排版配置 {material_type}")
        resolved_content_type = content_type or material_type
        if spec.paired:
            if not answer or source.name != answer.name or source.stem != pdf.stem:
                raise ValueError("题面、答案和 PDF 必须同名")
            check_markdown_pair(
                source,
                answer,
                material_type,
                content_type=resolved_content_type,
                reference_only=reference_only,
                extra_checker=extra_checker,
                forbidden_glyphs=forbidden_glyphs,
            )
        text = source.read_text(encoding="utf-8")
        if not spec.paired:
            cleaned = re.sub(r"(?<!\w)\$[0-9]+\b", "", text) if resolved_content_type == "english" else text
            if "$" in cleaned or re.search(r"\\(?:frac|dfrac|begin|sqrt|times|cdot)\b", cleaned):
                raise ValueError("打印稿含未转换的 LaTeX 公式，请核对源文件")
        title = markdown_title(text, "打印稿")
        docx = pdf.with_suffix(".docx")
        profile_name = cfg.profiles[material_type]
        font = cfg.profile_fonts.get(profile_name)
        max_pages = cfg.max_pages.get(material_type)
        render_markdown(source, docx, profile_name=profile_name, font=font)
        check_docx(docx, title, font=font or DEFAULT_DOCX_FONT)
        with tempfile.TemporaryDirectory(dir=pdf.parent) as tmp:
            temp = Path(tmp)
            subprocess.run(
                [
                    "libreoffice",
                    "-env:UserInstallation=" + (temp / "lo").resolve().as_uri(),
                    "--headless",
                    "--convert-to",
                    "pdf",
                    "--outdir",
                    str(pdf.parent),
                    str(docx),
                ],
                check=True,
                env=libreoffice_environment(temp),
                stdout=subprocess.PIPE,
            )
        check_pdf(
            pdf,
            title,
            text,
            max_pages,
            ignored_terms=cfg.ignored_terms,
            a4_points=cfg.a4_points,
            tolerance=cfg.tolerance,
        )
    elif renderer == "tex":
        builder = tex_builder or spec.tex_builder
        if builder is not None:
            tex = pdf.with_suffix(".tex")
            md = pdf.with_suffix(".md")
            builder(source, tex, md)
        else:
            tex = source
        compile_xelatex(tex, pdf, spec.passes, label_pattern=cfg.label_pattern)
    elif renderer == "image":
        images = find_images(source)
        build_image_pdf(images, pdf, title=pdf.stem, **(image_options or {}))
    else:
        raise ValueError(f"未知排版方式 {renderer}")
    return inspect_pdf(pdf, renderer, a4_points=cfg.a4_points, tolerance=cfg.tolerance)
