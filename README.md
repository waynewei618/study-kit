# study-kit

通用打印排版、产物校验、两阶段暂存发布与教材归档 Python 引擎包（Python `>= 3.11`）。本仓库仅包含与具体学生、学校或个人目录解耦的通用代码、字体资源、离线测试与技术规范。

## 安装

核心与开发依赖：

```bash
pip install -e ".[dev]"
```

如教材归档需要浏览器登录态捕获（仅当源站要求登录时使用）：

```bash
pip install -e ".[textbook]"
```

系统依赖：

- Word 转 PDF：`libreoffice-writer`
- PDF 元信息与文本提取校验：`poppler-utils`（`pdfinfo`、`pdftotext`）
- 基础字体：`fonts-dejavu-core`、`fonts-noto-cjk`
- 可选 XeLaTeX 编译：`xelatex`

## 模块清单

- `study_kit.render_docx_print`：Markdown → A4 DOCX 渲染器（宋体五号、1.2 倍行距、原生表格、OMML 分数与上下标、拼音注音、横纵向切换、留白指令与 `StudyKit Rare Han` 生僻字子集）。
- `study_kit.build_image_pdf`：图片自然排序、黑边自动裁切与 A4 高清 PDF 聚合（默认优先 Arphic UMing 字体，缺失时回退 ReportLab `STSong-Light` CID 字体）。
- `study_kit.build_print_material`：统一构建与验收入口，保留 `libreoffice_environment`、`check_delivery_directory`、`printable_math`、`publish`、`compile_xelatex`、`inspect_pdf`、`render_material`，支持通过 `PrintLayoutConfig` / `RenderKindSpec` / `tex_builder` 注入排版配置与自定义 TeX 构建钩子。
- `study_kit.publication`：`Publication` 两阶段暂存与目检发布器，接受 `allowed_roots`（允许写入的相对目录白名单）和 `pending_dir`（待验收目录）。
- `study_kit.print_validation_common`：共用的 Markdown 标题/题号解析与 Poppler PDF 文本、页脚提取工具。
- `study_kit.validate_print_material`：题答 Markdown、DOCX 与 PDF 通用契约校验，支持 `content_type`、`reference_only`、`extra_checker`、`forbidden_glyphs` 与 `ignored_terms`（用于过滤自定义页眉词/学生称呼，不再硬编码姓名）。
- `study_kit.validate_grading_report`：作业批改报告结构与多模态（视觉/文档/音频）证据校验，学生名、标题、字段和核验词均通过 `GradingReportConfig` 传入。
- `study_kit.archive_smartedu_textbooks`：国家中小学智慧教育平台上海五四制教材查询、校验与增量归档，`output_dir`、`work_dir` 与 `tracking_path` 均通过参数传入。
- `study_kit.fonts`：包内静态字体资源 `RareHan.ttf`（家族名 `StudyKit Rare Han`，仅保留 `U+2E26B`）与 `ARPHIC_PUBLIC_LICENSE.txt`，通过 `importlib.resources` 定位。

## 快速示例

```python
from pathlib import Path
from study_kit import (
    GradingReportConfig,
    PrintLayoutConfig,
    Publication,
    RenderKindSpec,
    render_material,
    validate_report_text,
)

# 1. 构建并校验成对打印材料（可自定义忽略词与 TeX 钩子）
layout = PrintLayoutConfig(
    ignored_terms=("示例姓名",),
    kinds={
        "handout": RenderKindSpec(renderer="word", paired=True),
        "tex": RenderKindSpec(renderer="tex", passes=3, tex_builder=None),
    },
)
pages = render_material(
    "handout",
    Path("source/sample.md"),
    Path("staging/sample.pdf"),
    material_type="math",
    answer=Path("check/sample.md"),
    layout=layout,
)

# 2. 两阶段暂存与目检发布
pub = Publication(
    Path("workspace"),
    Path("tmp_stage"),
    allowed_roots=("outputs", "archive"),
    pending_dir=Path("workspace/pending"),
)

# 3. 参数化批改报告校验
cfg = GradingReportConfig(student="Alex")
counts = validate_report_text(Path("report.md").read_text(encoding="utf-8"), cfg)
```

## 文档

- [共用 DOCX 打印版式](docs/docx_print_layout.md)
- [Markdown 公式与流程图书写规范](docs/markdown_formula_guide.md)
- [上海五四制教材归档说明](docs/smartedu.md)

## 字体许可证

包内 `src/study_kit/fonts/RareHan.ttf` 为 BabelStone Han 16.0.3 的最小子集（仅保留 `U+2E26B`，家族名改为 `StudyKit Rare Han`），遵循同目录 `src/study_kit/fonts/ARPHIC_PUBLIC_LICENSE.txt`。

## 测试

```bash
pytest -q
```

端到端 LibreOffice/Poppler 测试会在缺少系统依赖时自动跳过。
