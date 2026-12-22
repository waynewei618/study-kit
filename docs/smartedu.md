# 上海五四制教材归档说明

`study_kit.archive_smartedu_textbooks` 用于从国家中小学智慧教育平台查询、校验并增量归档上海五四制小学（一至五年级）与初中（六至九年级）教材 PDF。

输出目录 `output_dir`、浏览器工作目录 `work_dir` 与跟踪文件路径 `tracking_path` 均由调用方显式传入，库内不绑定任何本机目录。

## 目录组织规则

在 `<output_dir>` 下按学段、年级保存相对路径：

- 普通分册：`<学段>/<年级>/<学科><年级><册次>.pdf`，例如 `小学/一年级/语文一年级上册.pdf`、`初中/八年级/化学八年级全一册.pdf`。
- 历史按册号命名：七年级为《中国历史》第一、二册，八年级为第三、四册，九年级为《世界历史》第一、二册。
- 地理与配套图册分开保存；艺术课程中的舞蹈、影视、戏剧分别成册。

## 筛选范围

仅保留 `assets_document` 原始 PDF，并排除盲校、聋校、培智与教师用书：

| 版本 | 学科 |
| --- | --- |
| 统编版 | 语文、道德与法治、历史 |
| 沪教版 | 数学、英语、生物学、舞蹈、影视、戏剧 |
| 沪科技版 | 科学、物理、化学 |
| 中华中图版、配套中图中华地图版 | 地理、地理图册 |
| 沪书画版、沪音版 | 美术、音乐 |

## 调用方式

```python
from pathlib import Path
from study_kit.archive_smartedu_textbooks import run

# 批量增量更新
exit_code = run(
    output_dir=Path("<output_dir>"),
    work_dir=Path("<work_dir>"),
)

# 按平台详情页 contentId 更新单册
exit_code = run(
    output_dir=Path("<output_dir>"),
    work_dir=Path("<work_dir>"),
    content_id="<content_id>",
)
```

批量与单册共用跟踪文件（默认 `<output_dir>/教材跟踪.jsonl`，也可通过 `tracking_path` 覆写），记录相对路径、`content_id`、版本、页数与校验值。

- 同一分册按出版年份和平台更新时间取最新记录；旧版或范围外的 `content_id` 会被拒绝。
- 下载结果写入同目录临时 `.part` 文件，依次校验文件大小、PDF 文件头与 `%%EOF` 标记、源文件 MD5（如提供）及 PyMuPDF 可打开性后，再原子替换目标文件；校验失败保留原册。
- 复用已有文件时会比对 SHA-256。

## 登录态与依赖

仅当 PDF 源站返回 HTTP 401/403 时，才会调用 `BrowserAuthSession` 启动本机 Google Chrome/Chromium 复用登录会话。该可选路径依赖 Playwright：

```bash
pip install "study-kit[textbook]"
```

浏览器会话目录位于 `<work_dir>/.chrome-profile/`。教材 PDF、跟踪清单和浏览器资料均不应提交到 Git。
