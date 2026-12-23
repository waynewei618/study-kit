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

- Word 转 PDF：`libreoffice-writer` 和 `libreoffice-math`，后者用于转换原生 Word 公式。
- PDF 元信息与文本提取校验：`poppler-utils`（`pdfinfo`、`pdftotext`）
- 基础字体：`fonts-dejavu-core`、`fonts-noto-cjk`
- 可选 XeLaTeX 编译：`xelatex`

## 模块清单

- `study_kit.render_docx_print`：Markdown → A4 DOCX 渲染器（宋体五号、1.2 倍行距、原生表格、OMML 分数与上下标、拼音注音、横纵向切换、留白指令与 `StudyKit Rare Han` 生僻字子集）。
- `study_kit.build_image_pdf`：图片自然排序、黑边自动裁切与 A4 高清 PDF 聚合（默认优先 Arphic UMing 字体，缺失时回退 ReportLab `STSong-Light` CID 字体）。
- `study_kit.print_pdf`：通过本机 CUPS 队列提交 PDF，返回打印作业编号。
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

## 发布清单与远端交付

`Publication.finish()` 直发完成或 `Publication.approve()` 本地替换完成后，生成 `PublishManifest` 并按配置顺序调用 `ArtifactSink.publish(manifest, root)`。清单只列出本次经 `stage()` 或 `copy()` 提交的文件。`ArtifactRecord` 记录以 `/` 分隔的相对路径、SHA-256、字节数、MIME 类型和页数。PDF 页数来自发布前填写的 `Publication.pages`，键为同一相对路径。清单包含调用方配置的 `workspace`、`flow`、发布任务 `key`、目检码和 UTC 发布时间。直发的目检码为 `null`。

`handouts(folder, pattern="[0-9][0-9][0-9]_*.pdf")` 返回相对 `folder` 的排序文件名。目检时按原 glob 重新核对，调用方可传入其他命名模式。

本地提交完成时返回 `status="完成"`，`manifest_path` 指向 `pending_dir/published/` 中的 JSON。`sink_receipts` 按配置顺序记录每个 sink 的回执或错误，任一 sink 失败时 `sink_status="失败"`，其余 sink 仍会执行。即使在另一个进程中目检，仍使用准备时记录的 `workspace` 和 `flow`。调用 `approve()` 的进程负责传入实际执行交付的 sink。

发布器在替换本地成品前持久化临时清单，替换成功后再将清单原子重命名为正式 JSON。临时清单写入失败时，原有成品和待发布文件可用于重试 `finish()` 或 `approve()`。如果本地替换已完成但清单重命名失败，返回 `manifest_error`，`manifest_path` 指向可读的临时清单，待目检目录保留，调用方可使用下方的 `retry()` 重传。

```python
import json
import os
from pathlib import Path

from study_kit import HttpArtifactSink, Publication, PublishManifest

root = Path("workspace")
sink = HttpArtifactSink(
    endpoint=os.environ["ARTIFACT_ENDPOINT"],
    headers=json.loads(os.environ.get("ARTIFACT_HEADERS", "{}")),
    target_root=os.environ.get("ARTIFACT_TARGET_ROOT", ""),
)
pub = Publication(
    root,
    Path("tmp_stage"),
    allowed_roots=("outputs",),
    pending_dir=root / "pending",
    sinks=(sink,),
    workspace="print",
    flow="handout",
)

# 只重传失败的 sink，复用本地提交的文件和清单。
def retry(manifest_path: Path) -> dict:
    return sink.publish(PublishManifest.read(manifest_path), root)
```

HTTP 接收端接受单次 `POST multipart/form-data`。`target_root` 是目标位置文本，`manifest` 是 JSON 文件，重复的 `files` 字段各携带一个交付文件，`filename` 为清单中的相对路径。接收端成功时返回 2xx 和 JSON 对象，或返回 2xx 空响应。HTTP sink 在发出请求前检查文件大小和 SHA-256，若文件已被改写则报错。稳定的清单可供接收端在重传时去重。

## 图片 PDF 和校验命令

从包根导入 `build_image_pdf` 后可直接调用 `build_image_pdf(images, output_pdf)`。自定义 ReportLab 构建器可调用 `register_footer_font(font_path)` 获取字体名，再调用 `draw_page_footer(canvas, page_width, filename, page_number, total_pages, font_name=font_name)`。

`python -m study_kit.validate_print_material` 支持 `--content-type` 覆盖 Markdown 学科校验，`--reference-only` 允许无题号的资料，`--odd-page-exempt-markers` 接收零个或多个空格分隔的标记，替换默认的 `最低量`。标记出现在源文时，校验器省略奇数页提醒。

## 本机打印

安装并启动 CUPS。可以用打印机提供的局域网主机名（例如 mDNS 的 `.local` 名称）建立队列：IP 地址改变时，系统会重新解析名称，无须修改队列；这依赖局域网名称解析正常工作。也可以在路由器 DHCP 设置中为打印机的 MAC 地址保留 IP，再使用该 IP。IPP 路径和主机名因设备而异，应先查看打印机文档或发现结果。支持 IPP Everywhere 的设备可使用如下命令（需要打印机管理权限）：

```bash
lpadmin -p office -E -v ipp://PRINTER_HOST/ipp/print -m everywhere
lpstat -v
python -m study_kit.print_pdf document.pdf --printer office --copies 1
lpstat -o office
```

也可调用 `from study_kit.print_pdf import print_pdf`，例如 `print_pdf(Path("document.pdf"), printer="office")`。`sides` 支持 `one-sided`、`two-sided-long-edge` 和 `two-sided-short-edge`，默认双面长边翻页。页面方向交给 CUPS 根据 PDF 和队列设置处理，不强制横向或纵向；打印机和队列必须支持选定选项。返回值是 CUPS 作业编号，表示任务已提交，不代表纸张已打印；可用 `lpstat -W completed -o office` 查看已完成作业。提交失败不会自动重试；若提交结果不明确，先检查队列，避免重复打印。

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
