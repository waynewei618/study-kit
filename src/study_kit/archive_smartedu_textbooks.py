#!/usr/bin/env python3
"""归档上海五四制小学、初中教材。单册和批量共用同一份最新分册目录。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Iterable

import fitz

TRACKING_FILENAME = "教材跟踪.jsonl"
VERSION_URL = (
    "https://s-file-2.ykt.cbern.com.cn/zxx/ndrs/resources/"
    "tch_material/version/data_version.json"
)
DETAIL_URL_TEMPLATE = (
    "https://s-file-2.ykt.cbern.com.cn/zxx/ndrv2/resources/"
    "tch_material/details/{content_id}.json"
)
HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://basic.smartedu.cn/tchMaterial",
}
REQUEST_DELAY_SECONDS = 8
MAX_ATTEMPTS = 5
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}
DOWNLOAD_TIMEOUT = 180
DETAIL_TIMEOUT = 60
NO_PROXY_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
AUTH_STATUS = {401, 403}
CHROME_HOME_URL = "https://basic.smartedu.cn/"

GRADES = {
    "小学": ("一年级", "二年级", "三年级", "四年级", "五年级"),
    "初中": ("六年级", "七年级", "八年级", "九年级"),
}
STAGES = {f"{stage}（五·四学制）": stage for stage in GRADES}
VERSIONS = {
    "语文": "统编版", "道德与法治": "统编版", "历史": "统编版",
    "数学": "沪教版", "英语": "沪教版", "生物学": "沪教版",
    "科学": "沪科技版", "物理": "沪科技版", "化学": "沪科技版",
    "地理": "中华中图版", "地理图册": "配套中图中华地图版",
    "艺术·美术": "沪书画版", "艺术·音乐": "沪音版", "艺术·舞蹈/影视/戏剧": "沪教版",
}
# 平台把历史书名放在年级标签中。上海从七年级开始使用中国历史第一册。
HISTORY_GRADES = {
    "中国历史第一册": "七年级", "中国历史第二册": "七年级",
    "中国历史第三册": "八年级", "中国历史第四册": "八年级",
    "世界历史第一册": "九年级", "世界历史第二册": "九年级",
}


def normalize_stage(value: str) -> str:
    return value.replace("•", "·").replace("・", "·").strip()


def json_title(item: dict[str, Any]) -> str:
    title = item.get("global_title")
    if isinstance(title, dict):
        return str(title.get("zh-CN") or title.get("en-US") or "").strip()
    return str(title or item.get("title") or "").strip()


def make_record(item: dict[str, Any], dataset_version: int) -> dict[str, Any] | None:
    custom = item.get("custom_properties") or {}
    if item.get("resource_type_code") != "assets_document" or custom.get("format") != "pdf":
        return None
    tags = {t.get("tag_dimension_id"): t.get("tag_name") or "" for t in item.get("tag_list") or []}
    stage = STAGES.get(normalize_stage(tags.get("zxxxd", "")))
    if not stage:
        return None
    subject, version = tags.get("zxxxk"), tags.get("zxxbb")
    if not version or VERSIONS.get(subject) != version:
        return None
    title = json_title(item)
    if not item.get("id") or not title or any(t in title for t in ("盲校", "聋校", "培智", "教师用书")):
        return None
    grade, volume = tags.get("zxxnj", ""), tags.get("zxxcc", "")
    if subject == "历史":
        subject = grade
        name = subject + volume
        grade = HISTORY_GRADES.get(name)
        if name not in title:
            return None
    else:
        subject = subject.removeprefix("艺术·")
        if subject == "舞蹈/影视/戏剧":
            # 八年级三门课都标为上/下册，九年级的册次标签另有科目前缀。
            subject = next((s for s in subject.split("/") if s in title), None)
            if not subject:
                return None
            volume = volume.removeprefix(subject)
        if volume not in ("上册", "下册", "全一册"):
            return None
        name = subject + grade + volume
    if grade not in GRADES[stage]:
        return None
    year = re.search(r"\d{4}", tags.get("bknd", ""))
    providers = item.get("provider_list") or []
    return {
        "content_id": item["id"].lower(),
        "title": title,
        "provider": providers[0].get("name", "") if providers else "",
        "version": version,
        "school_system": "五四学制",
        "stage_bucket": stage,
        "grade": grade,
        "subject": subject,
        "volume": volume,
        "year": int(year[0]) if year else 0,
        "update_time": item.get("update_time") or "",
        "dataset_version": dataset_version,
        "expected_size": int(custom.get("size") or 0) or None,
        "relative_path": f"{stage}/{grade}/{name}.pdf",
    }


def edition(record: dict[str, Any]) -> tuple[int, str]:
    return record["year"], record["update_time"]


def fetch_catalog() -> dict[str, dict[str, Any]]:
    version = fetch_with_retry(VERSION_URL)
    urls = version["urls"]
    if isinstance(urls, str):
        urls = urls.split(",")
    latest = {}
    for url in urls:
        for item in fetch_with_retry(url.strip()):
            record = make_record(item, version["module_version"])
            if not record:
                continue
            path = record["relative_path"]
            if path not in latest or edition(record) > edition(latest[path]):
                latest[path] = record
    if not latest:
        raise ValueError("平台目录中没有匹配的上海五四制教材，请检查索引和学制标签")
    return latest


def fetch_with_retry(url: str, timeout: int = 60) -> Any:
    last_error: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            request = urllib.request.Request(url, headers=HTTP_HEADERS)
            with NO_PROXY_OPENER.open(request, timeout=timeout) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return json.loads(response.read().decode(charset, errors="replace"))
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in RETRYABLE_STATUS:
                raise
        except (TimeoutError, urllib.error.URLError, OSError, json.JSONDecodeError) as exc:
            last_error = exc
        if attempt < MAX_ATTEMPTS:
            time.sleep(min(2 ** (attempt - 1), 16))
    raise RuntimeError(f"请求失败（{MAX_ATTEMPTS} 次）：{url}: {last_error}")


class AuthenticationRequired(RuntimeError):
    """Raised when the PDF storage requires a logged-in platform session."""


class BrowserAuthSession:
    """仅在源站需要登录时启动浏览器，批量任务复用会话。"""

    def __init__(self, profile_dir: Path) -> None:
        self.profile_dir = profile_dir
        self.playwright: Any = None
        self.context: Any = None
        self.page: Any = None

    def _start_browser(self) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise RuntimeError(
                "PDF 源站要求登录；批量恢复需要 playwright，请安装 study-kit[textbook]。"
            ) from exc

        executable = shutil.which("google-chrome") or shutil.which("chromium")
        if not executable:
            raise RuntimeError("PDF 源站要求登录，但本机没有找到 Google Chrome/Chromium")
        self.profile_dir.mkdir(parents=True, exist_ok=True)
        self.playwright = sync_playwright().start()
        self.context = self.playwright.chromium.launch_persistent_context(
            user_data_dir=str(self.profile_dir),
            executable_path=executable,
            headless=False,
            accept_downloads=True,
            viewport={"width": 1368, "height": 900},
            args=["--no-sandbox", "--no-proxy-server"],
        )
        self.page = self.context.new_page()
        self.page.goto(
            CHROME_HOME_URL,
            wait_until="domcontentloaded",
            timeout=DETAIL_TIMEOUT * 1000,
        )

    @staticmethod
    def _usable_headers(headers: dict[str, str]) -> dict[str, str]:
        skipped = {
            "accept-encoding",
            "cache-control",
            "connection",
            "content-length",
            "host",
            "if-match",
            "if-modified-since",
            "if-none-match",
            "if-range",
            "if-unmodified-since",
            "pragma",
            "range",
            "sec-fetch-dest",
            "sec-fetch-mode",
            "sec-fetch-site",
        }
        return {
            key: value
            for key, value in headers.items()
            if not key.startswith(":") and key.lower() not in skipped
        }

    def get_download_info(self, content_id: str) -> tuple[str, dict[str, str]]:
        if self.page is None:
            self._start_browser()
        time.sleep(REQUEST_DELAY_SECONDS)
        detail_path = (
            "/tchMaterial/detail?contentType=assets_document&contentId="
            f"{urllib.parse.quote(content_id)}&catalogType=tchMaterial&subCatalog=tchMaterial"
        )

        def is_pdf_response(response: Any) -> bool:
            return (
                response.status in (200, 206)
                and ".pdf" in response.url.lower()
                and "viewer.html" not in response.url.lower()
            )

        for attempt in range(2):
            try:
                with self.page.expect_response(
                    is_pdf_response,
                    timeout=DOWNLOAD_TIMEOUT * 1000,
                ) as pdf_response:
                    self.page.evaluate(
                        "path => { history.pushState({}, '', path); "
                        "window.dispatchEvent(new PopStateEvent('popstate')); }",
                        detail_path,
                    )
                response = pdf_response.value
                headers = self._usable_headers(response.request.all_headers())
                return response.url, headers
            except Exception as exc:  # noqa: BLE001
                if attempt == 0:
                    body_text = self.page.locator("body").inner_text(timeout=5_000)
                    if "需要登录才可以查看" not in body_text:
                        raise AuthenticationRequired(
                            f"浏览器未捕获到 PDF 请求：{type(exc).__name__}: {exc}"
                        ) from exc
                    self.page.goto(
                        CHROME_HOME_URL,
                        wait_until="domcontentloaded",
                        timeout=DETAIL_TIMEOUT * 1000,
                    )
                    print(
                        "PDF 源站要求登录。请在刚打开的 Chrome 窗口中登录国家中小学智慧教育平台，"
                        "登录完成后回到终端按回车继续。",
                        flush=True,
                    )
                    try:
                        input()
                    except EOFError as input_exc:
                        raise AuthenticationRequired(
                            "PDF 源站要求登录；当前终端不可交互，请先完成登录后重新运行归档命令。"
                        ) from input_exc
                    continue
                raise AuthenticationRequired(
                    f"登录后仍未捕获到 PDF 请求：{type(exc).__name__}: {exc}"
                ) from exc
        raise AuthenticationRequired("未能取得 PDF 浏览器授权")

    def close(self) -> None:
        if self.context is not None:
            self.context.close()
            self.context = None
        if self.playwright is not None:
            self.playwright.stop()
            self.playwright = None
        self.page = None


def extract_source(detail: dict[str, Any], content_id: str) -> dict[str, Any]:
    items = detail.get("ti_items")
    if not isinstance(items, list):
        raise ValueError("详情 JSON 中没有 ti_items")

    source_item = next(
        (
            item
            for item in items
            if isinstance(item, dict)
            and item.get("ti_file_flag") == "source"
            and str(item.get("ti_format") or "").lower() == "pdf"
        ),
        None,
    )
    if source_item is None:
        raise ValueError(f"{content_id} 详情 JSON 中没有原始 PDF 文件")

    storages = source_item.get("ti_storages") or []
    if not isinstance(storages, list):
        storages = []
    urls = [str(url).strip() for url in storages if str(url).strip()]
    if not urls and source_item.get("ti_storage"):
        urls = [str(source_item["ti_storage"])]
    if not urls:
        raise ValueError(f"{content_id} 详情 JSON 中没有 PDF 下载地址")

    expected_size = source_item.get("ti_size")
    try:
        expected_size = int(expected_size) if expected_size is not None else None
    except (TypeError, ValueError):
        expected_size = None
    return {
        "expected_size": expected_size,
        "expected_md5": str(source_item.get("ti_md5") or ""),
        "urls": urls,
    }


def quote_url(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    path = urllib.parse.quote(parsed.path, safe="/%:@!$&'()*+,;=-._~%")
    return urllib.parse.urlunsplit(
        (parsed.scheme, parsed.netloc, path, parsed.query, parsed.fragment)
    )


def verify_pdf(path: Path, expected_size: int | None, expected_md5: str) -> dict[str, Any]:
    actual_size = path.stat().st_size
    if expected_size is not None and actual_size != expected_size:
        raise ValueError(f"文件大小不匹配：期望 {expected_size}，实际 {actual_size}")
    md5 = hashlib.md5()
    sha256 = hashlib.sha256()
    with path.open("rb") as handle:
        if handle.read(5) != b"%PDF-":
            raise ValueError("下载结果不是 PDF")
        handle.seek(max(0, actual_size - 2048))
        if b"%%EOF" not in handle.read():
            raise ValueError("PDF 缺少结束标记")
        handle.seek(0)
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            md5.update(chunk)
            sha256.update(chunk)
    if re.fullmatch(r"[0-9a-fA-F]{32}", expected_md5) and md5.hexdigest() != expected_md5.lower():
        raise ValueError("MD5 不匹配")
    with fitz.open(path, filetype="pdf") as doc:
        if doc.needs_pass or doc.is_repaired or not doc.page_count:
            raise ValueError("PDF 加密、损坏或没有页面")
        for page in doc:
            if page.rect.is_empty:
                raise ValueError(f"PDF 第 {page.number + 1} 页尺寸异常")
        return {
            "actual_size": actual_size,
            "actual_md5": md5.hexdigest(),
            "sha256": sha256.hexdigest(),
            "pages": doc.page_count,
        }


def download_file(
    urls: list[str], dest_part: Path, extra_headers: dict[str, str] | None = None
) -> str:
    last_error: Exception | None = None
    headers = dict(HTTP_HEADERS)
    if extra_headers:
        headers.update(extra_headers)
    for url in urls:
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                time.sleep(1.0)
                request = urllib.request.Request(quote_url(url), headers=headers)
                with NO_PROXY_OPENER.open(request, timeout=DOWNLOAD_TIMEOUT) as response:
                    content_type = response.headers.get("Content-Type", "").lower()
                    if response.status not in (200, 206):
                        raise RuntimeError(f"HTTP {response.status}")
                    with dest_part.open("wb") as handle:
                        while True:
                            chunk = response.read(1024 * 1024)
                            if not chunk:
                                break
                            handle.write(chunk)
                    if content_type and "pdf" not in content_type and "octet-stream" not in content_type:
                        raise ValueError(f"响应类型不是 PDF：{content_type}")
                return url
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code in AUTH_STATUS:
                    raise AuthenticationRequired(
                        f"PDF 镜像需要登录：HTTP {exc.code}"
                    ) from exc
                if exc.code not in RETRYABLE_STATUS:
                    break
            except (TimeoutError, urllib.error.URLError, OSError, RuntimeError, ValueError) as exc:
                last_error = exc
            if attempt < MAX_ATTEMPTS:
                time.sleep(min(2 ** (attempt - 1), 16))
    raise RuntimeError(f"所有 PDF 镜像下载失败：{last_error}")


def read_tracking(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {record["relative_path"]: record for record in records}


def write_tracking(path: Path, records: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, prefix=".tracking-", delete=False
    ) as handle:
        for record in sorted(records, key=lambda r: r["relative_path"]):
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(handle.name, path)


def download_record(
    record: dict[str, Any],
    browser: BrowserAuthSession,
    *,
    output_dir: Path,
) -> dict[str, Any]:
    content_id = record["content_id"]
    detail = fetch_with_retry(DETAIL_URL_TEMPLATE.format(content_id=content_id))
    source = extract_source(detail, content_id)
    expected_size = source["expected_size"] or record["expected_size"]
    dest = output_dir / record["relative_path"]
    dest.parent.mkdir(parents=True, exist_ok=True)
    # 同一目录内校验后原子替换，下载中断时保留原册。
    with tempfile.NamedTemporaryFile(dir=dest.parent, suffix=".part", delete=False) as handle:
        part = Path(handle.name)
    try:
        try:
            download_file(source["urls"], part)
        except AuthenticationRequired:
            url, headers = browser.get_download_info(content_id)
            download_file([url], part, headers)
        checked = verify_pdf(part, expected_size, source["expected_md5"])
        os.replace(part, dest)
        return {**record, **checked}
    finally:
        part.unlink(missing_ok=True)


def run(
    output_dir: Path,
    work_dir: Path,
    *,
    content_id: str | None = None,
    tracking_path: Path | None = None,
) -> int:
    """下载或增量更新教材 PDF 到 output_dir，浏览器登录资料存放于 work_dir。"""
    output_root = Path(output_dir)
    work_root = Path(work_dir)
    resolved_tracking = Path(tracking_path) if tracking_path is not None else output_root / TRACKING_FILENAME

    catalog = fetch_catalog()
    if content_id is not None:
        catalog = {path: r for path, r in catalog.items() if r["content_id"] == content_id}
        if not catalog:
            raise ValueError(f"{content_id} 不在上海五四制最新分册目录中，未下载")

    saved = read_tracking(resolved_tracking)
    browser = BrowserAuthSession(work_root / ".chrome-profile")
    failed = updated = 0
    try:
        for path, record in sorted(catalog.items()):
            dest = output_root / path
            previous = saved.get(path)
            try:
                if previous and dest.is_file():
                    if edition(previous) > edition(record):
                        raise ValueError("平台目录早于本地版本，已保留本地教材")
                    if (
                        previous["content_id"] == record["content_id"]
                        and edition(previous) == edition(record)
                        and previous["actual_size"] == dest.stat().st_size
                        and record["expected_size"] in (None, previous["actual_size"])
                    ):
                        with dest.open("rb") as handle:
                            if hashlib.file_digest(handle, "sha256").hexdigest() == previous["sha256"]:
                                continue
                saved[path] = download_record(record, browser, output_dir=output_root)
                write_tracking(resolved_tracking, saved.values())
                updated += 1
                print(f"已更新 {dest}", flush=True)
            except Exception as exc:
                failed += 1
                print(f"{path} 失败：{exc}", file=sys.stderr, flush=True)
    finally:
        browser.close()
    print(f"共 {len(catalog)} 册，更新 {updated} 册，沿用 {len(catalog) - updated - failed} 册，失败 {failed} 册")
    return 1 if failed else 0
