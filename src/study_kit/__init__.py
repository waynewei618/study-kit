"""Reusable print rendering, validation, staged publication, and textbook archiving engine."""

from .build_image_pdf import (
    build_image_pdf,
    detect_black_borders,
    draw_page_footer,
    find_images,
    natural_sort_key,
    register_footer_font,
)
from .build_print_material import (
    DEFAULT_A4_POINTS,
    DEFAULT_A4_TOLERANCE,
    DEFAULT_LAYOUT_CONFIG,
    DEFAULT_MATERIAL_PROFILES,
    DEFAULT_RENDER_KINDS,
    PrintLayoutConfig,
    RenderKindSpec,
    check_delivery_directory,
    compile_xelatex,
    inspect_pdf,
    libreoffice_environment,
    printable_math,
    publish,
    render_material,
)
from .fonts import RARE_HAN_FONT_FAMILY, RARE_HAN_FONT_FILENAME, rare_han_font_bytes
from .publication import (
    ArtifactRecord,
    ArtifactSink,
    HttpArtifactSink,
    Publication,
    PublishManifest,
    digest,
    fingerprint,
)
from .render_docx_print import STYLE_PROFILES, DocxFontConfig, render_markdown, validate_docx, validate_section_layout
from .validate_grading_report import (
    DEFAULT_AUDIT_TOKENS,
    DEFAULT_MEDIA_SUFFIXES,
    DEFAULT_REVIEW_PHRASES,
    GradingReportConfig,
    validate_report_text,
)
from .validate_print_material import check_docx, check_markdown_pair, check_pdf

__all__ = [
    "ArtifactRecord",
    "ArtifactSink",
    "DEFAULT_A4_POINTS",
    "DEFAULT_A4_TOLERANCE",
    "DEFAULT_AUDIT_TOKENS",
    "DEFAULT_LAYOUT_CONFIG",
    "DEFAULT_MATERIAL_PROFILES",
    "DEFAULT_MEDIA_SUFFIXES",
    "DEFAULT_RENDER_KINDS",
    "DEFAULT_REVIEW_PHRASES",
    "DocxFontConfig",
    "GradingReportConfig",
    "HttpArtifactSink",
    "PrintLayoutConfig",
    "Publication",
    "PublishManifest",
    "RARE_HAN_FONT_FAMILY",
    "RARE_HAN_FONT_FILENAME",
    "RenderKindSpec",
    "STYLE_PROFILES",
    "build_image_pdf",
    "check_delivery_directory",
    "check_docx",
    "check_markdown_pair",
    "check_pdf",
    "compile_xelatex",
    "detect_black_borders",
    "digest",
    "draw_page_footer",
    "find_images",
    "fingerprint",
    "inspect_pdf",
    "libreoffice_environment",
    "natural_sort_key",
    "printable_math",
    "publish",
    "rare_han_font_bytes",
    "register_footer_font",
    "render_markdown",
    "render_material",
    "validate_docx",
    "validate_report_text",
    "validate_section_layout",
]

__version__ = "0.2.0"
