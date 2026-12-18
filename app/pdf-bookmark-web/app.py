from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from flask import Flask, Response, abort, has_request_context, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import RequestEntityTooLarge


BASE_DIR = Path(__file__).resolve().parent
SCRIPT_PATH = BASE_DIR / "add_pdf_bookmarks_from_toc.py"
WORKER_PATH = BASE_DIR / "worker.py"
JOBS_DIR = Path(os.environ.get("PDF_BOOKMARK_JOBS_DIR", "/var/lib/pdf-bookmark-web/jobs"))
ANALYTICS_DB = Path(os.environ.get("PDF_BOOKMARK_ANALYTICS_DB", "/var/lib/pdf-bookmark-web/analytics.db"))
ADMIN_USER = os.environ.get("PDF_BOOKMARK_ADMIN_USER", "admin")
ADMIN_PASSWORD = os.environ.get("PDF_BOOKMARK_ADMIN_PASSWORD", "")
MAX_UPLOAD_BYTES = int(os.environ.get("PDF_BOOKMARK_MAX_UPLOAD_BYTES", str(512 * 1024 * 1024)))
PROCESS_TIMEOUT = int(os.environ.get("PDF_BOOKMARK_PROCESS_TIMEOUT", "900"))
CLEANUP_SECONDS = int(os.environ.get("PDF_BOOKMARK_CLEANUP_SECONDS", str(6 * 60 * 60)))
PUBLIC_BASE_URL = os.environ.get("PDF_BOOKMARK_PUBLIC_BASE_URL", "http://8.134.210.87").rstrip("/")

TOC_PAGES_RE = re.compile(r"^\s*\d+\s*(?:-\s*\d+\s*)?(?:,\s*\d+\s*(?:-\s*\d+\s*)?)*$")
PUBLIC_SITEMAP_PATHS = ("/", "/pdf-bookmark", "/help", "/privacy", "/downloads")
SUPPORTED_LANGS = {"zh", "en"}
DEFAULT_LANG = "zh"
LANG_COOKIE_MAX_AGE = 365 * 24 * 60 * 60
DESKTOP_LATEST_JSON_PATHS = (
    Path(os.environ["PDF_BOOKMARK_DESKTOP_LATEST_JSON"]) if os.environ.get("PDF_BOOKMARK_DESKTOP_LATEST_JSON") else None,
    Path("/var/www/pdf-bookmark-releases/pdf-bookmark-desktop/latest.json"),
    BASE_DIR.parent.parent / "桌面版软件" / "pdf-bookmark-desktop" / "latest.json",
    BASE_DIR.parent / "pdf-bookmark-desktop" / "latest.json",
)
ZOTERO_UPDATES_JSON_PATHS = (
    Path(os.environ["PDF_BOOKMARK_ZOTERO_UPDATES_JSON"]) if os.environ.get("PDF_BOOKMARK_ZOTERO_UPDATES_JSON") else None,
    Path("/var/www/zotero-pdf-toc-bookmarker/updates.json"),
    BASE_DIR.parent.parent / "xpi" / "zotero-pdf-toc-bookmarker" / "updates.json",
    BASE_DIR.parent / "zotero-pdf-toc-bookmarker" / "updates.json",
)

I18N = {
    "zh": {
        "app_title": "PDF书签自动生成助手",
        "feature": "功能介绍",
        "help": "帮助",
        "privacy": "隐私",
        "downloads": "软件下载",
        "back": "返回",
        "back_home": "返回首页",
        "today_views": "今日访问：{count}",
        "language": "语言",
        "chinese": "中文",
        "english": "English",
        "pdf_file": "PDF 文件",
        "toc_pages": "目录所在页",
        "toc_pages_placeholder": "例如 11-16 或 2-4,6",
        "page_offset": "页码偏移量（可选，通常不填）",
        "page_offset_placeholder": "不填默认取目录末页",
        "toc_layout": "目录格式",
        "double_column": "双栏",
        "single_column": "单栏",
        "upload_prepare": "准备上传...",
        "generate_pdf": "生成书签 PDF",
        "uploading": "正在上传 PDF...",
        "uploading_with_speed": "正在上传 PDF：{loaded} / {total} MB，约 {speed} MB/s",
        "upload_saving": "上传已到达服务器，正在保存文件...",
        "upload_saved": "PDF 已上传，填写目录参数后点击生成。",
        "upload_button": "上传中...",
        "saving_button": "保存中...",
        "submit_button": "提交中...",
        "created_job": "任务已创建，正在进入处理页面...",
        "upload_still_running": "PDF 还在上传，请等待上传完成。",
        "choose_pdf_first": "请先选择 PDF 文件。",
        "server_save_failed": "服务器保存文件失败，请重试。",
        "upload_failed": "上传失败，请重试。",
        "network_failed": "网络连接失败，请检查服务器是否可访问。",
        "submit_failed": "提交失败，请重试。",
        "contact": "如有任何问题，请联系 qq:1094839750 或者邮箱 ",
        "processing": "处理中",
        "processing_title": "处理中",
        "job_submitted": "任务已提交，正在处理 PDF。",
        "current_status": "当前状态",
        "waiting_status": "等待状态更新",
        "download_pdf": "下载 PDF",
        "logs": "处理日志",
        "state_uploaded": "已上传",
        "state_queued": "等待处理",
        "state_running": "正在处理",
        "state_completed": "处理成功",
        "state_failed": "处理失败",
        "status_refresh_failed": "状态刷新失败，请稍后刷新页面。",
        "completed": "处理完成",
        "failed": "处理失败",
        "windows_desktop": "Windows 桌面版",
        "local_run": "本地运行，不上传 PDF；支持中文/英文界面和联网更新。",
        "download_windows": "下载 Windows 版",
        "zotero_plugin": "Zotero 插件",
        "zotero_desc": "在 Zotero 中为 PDF 根据目录生成书签。当前 HTTP 站点先提供手动下载安装；自动更新需要 HTTPS 地址。",
        "download_zotero": "下载 Zotero 插件",
        "latest_version": "最新版本",
        "version_unknown": "未知",
        "feature_meta": "Bookmark Tool 可以根据 PDF 目录页自动生成书签，支持目录页范围、页码偏移量和单双栏目录。",
        "feature_h1": "功能介绍",
        "feature_h2_1": "PDF 目录书签自动生成",
        "feature_p1": "Bookmark Tool 用于把书籍目录转换成 PDF 阅读器左侧可点击的书签。上传 PDF 后，填写目录所在页，系统会读取目录条目、计算实际 PDF 页码，并生成带书签的新 PDF 文件。",
        "feature_h2_2": "适合处理的 PDF",
        "feature_p2": "文字版 PDF 可以直接读取目录文本。扫描版目录在没有可提取文字时会尝试 OCR 识别，但效果会受扫描清晰度、目录排版和页码位置影响。",
        "feature_h2_3": "核心配置",
        "feature_l1": "目录所在页：必填，填写 PDF 阅读器中看到的实际页码，例如 11-20。",
        "feature_l2": "页码偏移量：可选，不填时默认使用目录末页作为偏移量。",
        "feature_l3": "目录格式：默认双栏，也可以选择单栏。",
        "feature_h2_4": "本地版和网页端",
        "feature_p4": "网页端适合临时处理 PDF。本地 Windows 版可以在电脑上直接运行，文件不需要上传到服务器，并支持联网检查更新。",
        "help_meta": "Bookmark Tool 使用帮助：如何填写目录页、页码偏移量、单双栏目录，以及处理失败时如何排查。",
        "help_h1": "帮助",
        "help_h2_1": "如何填写目录所在页",
        "help_p1": "目录所在页使用 PDF 阅读器显示的实际页码，不是书内印刷页码。可以填写单页、连续范围或多个范围，例如 6、11-20、2-4,6。",
        "help_h2_2": "页码偏移量怎么填",
        "help_p2": "页码偏移量可以留空。留空时系统默认取目录最后一页作为偏移量。只有当生成后的书签页码整体偏前或偏后时，才需要手动填写。",
        "help_h2_3": "单栏和双栏目录",
        "help_p3": "不选择时默认按双栏目录处理。老书、教材或目录从上到下单列排列时，可以选择单栏。",
        "help_h2_4": "处理失败怎么办",
        "help_l1": "确认上传的是有效 PDF 文件。",
        "help_l2": "确认目录所在页填写的是实际 PDF 页码。",
        "help_l3": "如果目录是扫描图片，尽量使用清晰、正向、无严重倾斜的 PDF。",
        "help_l4": "如果目录里某些标题没有页码，它们可能不会生成书签。",
        "privacy_meta": "Bookmark Tool 隐私说明：网页端 PDF 仅用于生成书签，本地版不上传 PDF。",
        "privacy_h1": "隐私说明",
        "privacy_h2_1": "网页端文件处理",
        "privacy_p1": "网页端上传的 PDF 只用于生成带书签的 PDF 文件。处理完成后，生成文件会提供给用户下载。服务器会定期清理临时任务文件。",
        "privacy_h2_2": "本地版文件处理",
        "privacy_p2": "Windows 本地版在用户电脑上运行，不需要把 PDF 上传到服务器。联网功能仅用于检查软件更新。",
        "privacy_h2_3": "访问统计",
        "privacy_p3": "网站会记录基础访问统计，例如访问时间、路径、上传和下载事件，用于观察网站使用情况和排查问题。后台统计页面需要管理员登录。",
    },
    "en": {
        "app_title": "PDF Bookmark Assistant",
        "feature": "Features",
        "help": "Help",
        "privacy": "Privacy",
        "downloads": "Downloads",
        "back": "Back",
        "back_home": "Back Home",
        "today_views": "Today: {count}",
        "language": "Language",
        "chinese": "中文",
        "english": "English",
        "pdf_file": "PDF File",
        "toc_pages": "Table of Contents Pages",
        "toc_pages_placeholder": "e.g. 11-16 or 2-4,6",
        "page_offset": "Page Offset (optional)",
        "page_offset_placeholder": "Blank = last TOC page",
        "toc_layout": "TOC Layout",
        "double_column": "Double column",
        "single_column": "Single column",
        "upload_prepare": "Preparing upload...",
        "generate_pdf": "Generate Bookmarked PDF",
        "uploading": "Uploading PDF...",
        "uploading_with_speed": "Uploading PDF: {loaded} / {total} MB, about {speed} MB/s",
        "upload_saving": "Upload reached the server. Saving file...",
        "upload_saved": "PDF uploaded. Fill in the TOC settings and generate.",
        "upload_button": "Uploading...",
        "saving_button": "Saving...",
        "submit_button": "Submitting...",
        "created_job": "Task created. Opening processing page...",
        "upload_still_running": "The PDF is still uploading. Please wait.",
        "choose_pdf_first": "Please choose a PDF file first.",
        "server_save_failed": "The server could not save the file. Please try again.",
        "upload_failed": "Upload failed. Please try again.",
        "network_failed": "Network connection failed. Please check whether the server is reachable.",
        "submit_failed": "Submit failed. Please try again.",
        "contact": "For any questions, contact QQ:1094839750 or email ",
        "processing": "Processing",
        "processing_title": "Processing",
        "job_submitted": "Task submitted. Processing the PDF.",
        "current_status": "Current Status",
        "waiting_status": "Waiting for status",
        "download_pdf": "Download PDF",
        "logs": "Processing Log",
        "state_uploaded": "Uploaded",
        "state_queued": "Queued",
        "state_running": "Processing",
        "state_completed": "Completed",
        "state_failed": "Failed",
        "status_refresh_failed": "Could not refresh status. Please reload later.",
        "completed": "Completed",
        "failed": "Failed",
        "windows_desktop": "Windows Desktop",
        "local_run": "Runs locally without uploading PDFs; supports Chinese/English UI and online updates.",
        "download_windows": "Download for Windows",
        "zotero_plugin": "Zotero Plugin",
        "zotero_desc": "Generate PDF outline bookmarks from a table of contents in Zotero. Manual download is available on this HTTP site; automatic updates require an HTTPS address.",
        "download_zotero": "Download Zotero Plugin",
        "latest_version": "Latest Version",
        "version_unknown": "Unknown",
        "feature_meta": "Bookmark Tool generates PDF outline bookmarks from table of contents pages, with TOC page ranges, page offsets, and single/double column layouts.",
        "feature_h1": "Features",
        "feature_h2_1": "Automatic PDF TOC Bookmarks",
        "feature_p1": "Bookmark Tool converts a book table of contents into clickable PDF outline bookmarks. Upload a PDF, enter the TOC pages, and the system reads entries, calculates real PDF pages, and returns a bookmarked PDF.",
        "feature_h2_2": "Suitable PDFs",
        "feature_p2": "Text-based PDFs can be read directly. Scanned TOC pages may use OCR when no text is available; results depend on scan clarity, layout, and page number positions.",
        "feature_h2_3": "Core Settings",
        "feature_l1": "TOC pages: required. Use the actual page numbers shown by your PDF reader, for example 11-20.",
        "feature_l2": "Page offset: optional. If blank, the last TOC page is used as the default offset.",
        "feature_l3": "TOC layout: double column by default, with single column available.",
        "feature_h2_4": "Desktop and Web",
        "feature_p4": "The web version is useful for quick processing. The Windows desktop version runs on your computer, does not upload files, and supports online update checks.",
        "help_meta": "Bookmark Tool help: TOC pages, page offset, single/double column layouts, and troubleshooting.",
        "help_h1": "Help",
        "help_h2_1": "How to Enter TOC Pages",
        "help_p1": "Use the actual page numbers shown by your PDF reader, not printed book page numbers. You can enter one page, a range, or multiple ranges, such as 6, 11-20, or 2-4,6.",
        "help_h2_2": "How to Use Page Offset",
        "help_p2": "The page offset can be left blank. If blank, the system uses the last TOC page as the default offset. Only set it manually when generated bookmarks are consistently shifted.",
        "help_h2_3": "Single and Double Column TOCs",
        "help_p3": "Double column is the default. Choose single column for older books, textbooks, or TOCs arranged as one vertical list.",
        "help_h2_4": "Troubleshooting",
        "help_l1": "Confirm the uploaded file is a valid PDF.",
        "help_l2": "Confirm TOC pages use actual PDF page numbers.",
        "help_l3": "For scanned TOCs, use clear, upright PDFs without severe skew.",
        "help_l4": "TOC titles without page numbers may not be converted into bookmarks.",
        "privacy_meta": "Bookmark Tool privacy: web PDFs are only used for bookmark generation; the desktop version does not upload PDFs.",
        "privacy_h1": "Privacy",
        "privacy_h2_1": "Web File Processing",
        "privacy_p1": "Uploaded PDFs are used only to generate bookmarked PDFs. After processing, the generated file is provided for download. Temporary job files are cleaned regularly.",
        "privacy_h2_2": "Desktop File Processing",
        "privacy_p2": "The Windows desktop version runs on your computer and does not need to upload PDFs. Network access is used only to check for software updates.",
        "privacy_h2_3": "Usage Statistics",
        "privacy_p3": "The site records basic usage statistics, such as visit time, path, upload events, and download events, for operations and troubleshooting. The admin statistics page requires login.",
    },
}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES


class FormError(ValueError):
    pass


def current_lang() -> str:
    if not has_request_context():
        return DEFAULT_LANG
    requested = request.args.get("lang", "").lower()
    if requested in SUPPORTED_LANGS:
        return requested
    cookie_lang = request.cookies.get("lang", "").lower()
    if cookie_lang in SUPPORTED_LANGS:
        return cookie_lang
    return DEFAULT_LANG


def switch_lang_url(lang: str) -> str:
    values = dict(request.view_args or {})
    values.update(request.args.to_dict(flat=True))
    values["lang"] = lang
    if request.endpoint:
        return url_for(request.endpoint, **values)
    return url_for("index", lang=lang)


def load_json_from_paths(paths: tuple[Path | None, ...]) -> dict[str, Any]:
    for path in paths:
        if path and path.exists():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
    return {}


def desktop_release_info() -> dict[str, str]:
    data = load_json_from_paths(DESKTOP_LATEST_JSON_PATHS)
    return {
        "version": str(data.get("version") or ""),
        "download_url": str(data.get("download_url") or "/releases/pdf-bookmark-desktop/PDFBookmarkAssistant.exe"),
    }


def zotero_release_info() -> dict[str, str]:
    data = load_json_from_paths(ZOTERO_UPDATES_JSON_PATHS)
    updates = data.get("addons", {}).get("pdf-toc-bookmarker@zotero.local", {}).get("updates", [])
    latest = updates[-1] if updates else {}
    return {
        "version": str(latest.get("version") or ""),
        "download_url": str(latest.get("update_link") or "/zotero-pdf-toc-bookmarker/pdf-toc-bookmarker-0.3.8.xpi"),
    }


@app.context_processor
def inject_i18n() -> dict[str, Any]:
    lang = current_lang()
    return {
        "current_lang": lang,
        "html_lang": "zh-CN" if lang == "zh" else "en",
        "t": I18N[lang],
        "switch_lang_url": switch_lang_url,
    }


@app.after_request
def remember_language(response: Response) -> Response:
    requested = request.args.get("lang", "").lower()
    if requested in SUPPORTED_LANGS:
        response.set_cookie("lang", requested, max_age=LANG_COOKIE_MAX_AGE, samesite="Lax")
    return response


def init_analytics() -> None:
    ANALYTICS_DB.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(ANALYTICS_DB, timeout=10) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS analytics_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_type TEXT NOT NULL,
                occurred_at INTEGER NOT NULL,
                path TEXT,
                ip TEXT,
                user_agent TEXT,
                job_id TEXT,
                detail TEXT
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analytics_type_time ON analytics_events(event_type, occurred_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_analytics_time ON analytics_events(occurred_at)")


def client_ip() -> str | None:
    if not has_request_context():
        return None
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip()
    return request.remote_addr


def record_event(event_type: str, *, job_id: str | None = None, detail: Any = None, path: str | None = None) -> None:
    try:
        init_analytics()
        if has_request_context():
            event_path = path or request.path
            ip = client_ip()
            user_agent = request.headers.get("User-Agent", "")[:500]
        else:
            event_path = path
            ip = None
            user_agent = None
        detail_text = json.dumps(detail, ensure_ascii=False) if detail is not None else None
        with sqlite3.connect(ANALYTICS_DB, timeout=10) as conn:
            conn.execute(
                """
                INSERT INTO analytics_events
                    (event_type, occurred_at, path, ip, user_agent, job_id, detail)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (event_type, int(time.time()), event_path, ip, user_agent, job_id, detail_text),
            )
    except (OSError, sqlite3.Error):
        pass


def analytics_summary(days: int = 14) -> dict[str, Any]:
    init_analytics()
    since = int((datetime.now() - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    with sqlite3.connect(ANALYTICS_DB, timeout=10) as conn:
        conn.row_factory = sqlite3.Row
        totals = {
            row["event_type"]: row["count"]
            for row in conn.execute(
                "SELECT event_type, COUNT(*) AS count FROM analytics_events GROUP BY event_type"
            )
        }
        daily_rows = conn.execute(
            """
            SELECT date(occurred_at, 'unixepoch', 'localtime') AS day,
                   event_type,
                   COUNT(*) AS count
            FROM analytics_events
            WHERE occurred_at >= ?
            GROUP BY day, event_type
            ORDER BY day DESC
            """,
            (since,),
        ).fetchall()
        recent = conn.execute(
            """
            SELECT event_type,
                   datetime(occurred_at, 'unixepoch', 'localtime') AS occurred_at,
                   path,
                   job_id
            FROM analytics_events
            ORDER BY occurred_at DESC
            LIMIT 30
            """
        ).fetchall()

    daily: dict[str, dict[str, int]] = {}
    for row in daily_rows:
        daily.setdefault(row["day"], {})[row["event_type"]] = row["count"]

    return {
        "totals": totals,
        "daily": daily,
        "recent": recent,
        "days": days,
    }


def today_event_count(event_type: str) -> int:
    init_analytics()
    start = int(datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    with sqlite3.connect(ANALYTICS_DB, timeout=10) as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM analytics_events WHERE event_type = ? AND occurred_at >= ?",
            (event_type, start),
        ).fetchone()
    return int(row[0]) if row else 0


def require_admin() -> Response | None:
    auth = request.authorization
    if (
        ADMIN_PASSWORD
        and auth
        and secrets.compare_digest(auth.username or "", ADMIN_USER)
        and secrets.compare_digest(auth.password or "", ADMIN_PASSWORD)
    ):
        return None
    return Response(
        "Authentication required",
        401,
        {"WWW-Authenticate": 'Basic realm="PDF Bookmark Admin"'},
    )


def cleanup_old_jobs() -> None:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - CLEANUP_SECONDS
    for job_dir in JOBS_DIR.iterdir():
        if not job_dir.is_dir():
            continue
        try:
            if job_dir.stat().st_mtime < cutoff:
                shutil.rmtree(job_dir)
        except OSError:
            continue


def is_json_request() -> bool:
    accept = request.headers.get("Accept", "")
    return request.headers.get("X-Requested-With") == "XMLHttpRequest" or "application/json" in accept


def clean_download_name(raw_name: str | None) -> str:
    source_name = Path(raw_name or "document.pdf").name
    source_name = "".join(ch for ch in source_name if ch.isprintable()).strip()
    stem = Path(source_name).stem.strip(" .") or "document"
    return f"{stem}_bookmarked.pdf"


def normalized_toc_pages(value: str) -> str:
    value = value.strip()
    if not TOC_PAGES_RE.fullmatch(value):
        raise FormError("目录页格式不正确，请使用 2-4 或 2-4,6 这样的格式。")
    parts: list[str] = []
    for part in value.split(","):
        compact = part.replace(" ", "")
        if "-" in compact:
            start, end = compact.split("-", 1)
            if int(start) > int(end):
                raise FormError("目录页范围起始页不能大于结束页。")
        parts.append(compact)
    return ",".join(parts)


def toc_pages_last_page(toc_pages: str) -> int:
    last_page = 0
    for part in toc_pages.split(","):
        if "-" in part:
            _, end = part.split("-", 1)
        else:
            end = part
        last_page = max(last_page, int(end))
    return last_page


def parse_int_field(name: str, label: str, *, required: bool = True) -> int | None:
    value = request.form.get(name, "").strip()
    if not value:
        if required:
            raise FormError(f"{label}不能为空。")
        return None
    try:
        return int(value)
    except ValueError as exc:
        raise FormError(f"{label}必须是整数。") from exc


def validate_pdf_upload(input_path: Path) -> None:
    with input_path.open("rb") as file:
        if file.read(5) != b"%PDF-":
            raise FormError("上传的文件不是有效的 PDF。")


def build_command(input_path: Path, output_path: Path) -> list[str]:
    toc_pages = normalized_toc_pages(request.form.get("toc_pages", ""))
    page_offset = parse_int_field("page_offset", "页码偏移量", required=False)
    if page_offset is None:
        page_offset = toc_pages_last_page(toc_pages)
    toc_layout = request.form.get("toc_layout", "double") or "double"
    if toc_layout not in {"double", "single"}:
        raise FormError("目录格式参数不正确。")
    return [
        sys.executable,
        str(SCRIPT_PATH),
        str(input_path),
        "-o",
        str(output_path),
        "--toc-pages",
        toc_pages,
        "--page-offset",
        str(page_offset),
        "--toc-layout",
        toc_layout,
    ]


def valid_job_id(job_id: str) -> bool:
    try:
        return uuid.UUID(hex=job_id).hex == job_id
    except ValueError:
        return False


def job_dir_for(job_id: str) -> Path:
    if not valid_job_id(job_id):
        abort(404)
    return JOBS_DIR / job_id


def read_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_path = path.with_name(path.name + ".tmp")
    temp_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(temp_path, path)


def write_status(job_dir: Path, **updates: Any) -> None:
    status_path = job_dir / "status.json"
    status = read_json(status_path, {})
    status.update(updates)
    status["updated_at"] = int(time.time())
    write_json(status_path, status)
    try:
        os.utime(job_dir, None)
    except OSError:
        pass


def trim_logs(logs: str, limit: int = 24000) -> str:
    if len(logs) <= limit:
        return logs
    return logs[-limit:]


def start_worker(job_id: str) -> None:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    log_path = JOBS_DIR / job_id / "worker.log"
    popen_kwargs: dict[str, Any] = {
        "cwd": str(BASE_DIR),
        "env": env,
        "stdin": subprocess.DEVNULL,
    }
    if os.name == "nt":
        popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        popen_kwargs["start_new_session"] = True
        popen_kwargs["close_fds"] = True
    with log_path.open("ab") as log_file:
        subprocess.Popen(
            [sys.executable, str(WORKER_PATH), job_id],
            stdout=log_file,
            stderr=log_file,
            **popen_kwargs,
        )


def run_saved_job(job_id: str) -> int:
    if not valid_job_id(job_id):
        return 2
    job_dir = JOBS_DIR / job_id
    command_data = read_json(job_dir / "command.json")
    if not command_data:
        return 2

    command = command_data["command"]
    output_path = Path(command_data["output_path"])
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    started = time.time()
    write_status(job_dir, state="running", message="正在处理 PDF。", logs="")

    try:
        completed = subprocess.run(
            command,
            cwd=BASE_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=PROCESS_TIMEOUT,
            check=False,
        )
        logs = trim_logs("\n".join(part for part in (completed.stdout, completed.stderr) if part).strip())
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        logs = trim_logs("\n".join(part for part in (stdout, stderr) if part).strip())
        write_status(job_dir, state="failed", message=f"处理超时，已超过 {PROCESS_TIMEOUT} 秒。", logs=logs)
        record_event("job_failed", job_id=job_id, detail={"reason": "timeout"})
        return 1

    if completed.returncode != 0:
        write_status(job_dir, state="failed", message="PDF 书签生成失败。", logs=logs)
        record_event("job_failed", job_id=job_id, detail={"returncode": completed.returncode})
        return completed.returncode or 1
    if not output_path.exists() or output_path.stat().st_size == 0:
        write_status(job_dir, state="failed", message="脚本执行完成，但没有生成输出 PDF。", logs=logs)
        record_event("job_failed", job_id=job_id, detail={"reason": "missing_output"})
        return 1

    duration = time.time() - started
    write_status(
        job_dir,
        state="completed",
        message=f"处理完成，用时 {duration:.1f} 秒。",
        logs=logs,
    )
    record_event(
        "job_completed",
        job_id=job_id,
        detail={"duration": round(duration, 3), "output_size": output_path.stat().st_size},
    )
    return 0


def error_response(message: str, status_code: int):
    if is_json_request():
        return jsonify({"ok": False, "message": message}), status_code
    return render_template("result.html", success=False, message=message, logs=""), status_code


def save_uploaded_pdf(upload: Any) -> tuple[str, Path]:
    if not upload or not upload.filename:
        raise FormError("请选择 PDF 文件。")

    job_id = uuid.uuid4().hex
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=False)
    input_path = job_dir / "input.pdf"
    try:
        upload.save(input_path)
        validate_pdf_upload(input_path)
        download_name = clean_download_name(upload.filename)
        write_json(
            job_dir / "meta.json",
            {
                "download_name": download_name,
                "uploaded_name": upload.filename,
                "created_at": int(time.time()),
            },
        )
        write_status(job_dir, state="uploaded", message="PDF 已上传，等待生成书签。", logs="")
        record_event("file_uploaded", job_id=job_id, detail={"size": input_path.stat().st_size})
    except Exception:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    return job_id, job_dir


@app.get("/")
def index():
    cleanup_old_jobs()
    record_event("page_view", path="/")
    return render_template("index.html", today_views=today_event_count("page_view"))


@app.get("/robots.txt")
def robots_txt():
    content = f"User-agent: *\nAllow: /\n\nSitemap: {PUBLIC_BASE_URL}/sitemap.xml\n"
    return Response(content, content_type="text/plain; charset=utf-8")


@app.get("/sitemap.xml")
def sitemap_xml():
    today = datetime.now().date().isoformat()
    urls = "\n".join(
        f"""  <url>
    <loc>{PUBLIC_BASE_URL}{path}</loc>
    <lastmod>{today}</lastmod>
  </url>"""
        for path in PUBLIC_SITEMAP_PATHS
    )
    content = f"""<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
{urls}
</urlset>
"""
    return Response(content, content_type="application/xml; charset=utf-8")


@app.get("/pdf-bookmark")
def pdf_bookmark_intro():
    record_event("page_view", path="/pdf-bookmark")
    return render_template("pdf_bookmark.html")


@app.get("/help")
def help_page():
    record_event("page_view", path="/help")
    return render_template("help.html")


@app.get("/privacy")
def privacy_page():
    record_event("page_view", path="/privacy")
    return render_template("privacy.html")


@app.get("/downloads")
def downloads():
    record_event("page_view", path="/downloads")
    return render_template(
        "downloads.html",
        desktop_release=desktop_release_info(),
        zotero_release=zotero_release_info(),
    )


@app.get("/stats")
@app.get("/admin/stats")
def stats():
    auth_response = require_admin()
    if auth_response is not None:
        return auth_response
    return render_template("stats.html", summary=analytics_summary())


@app.post("/upload")
def upload_pdf():
    cleanup_old_jobs()
    try:
        job_id, _job_dir = save_uploaded_pdf(request.files.get("pdf_file"))
    except FormError as exc:
        return error_response(str(exc), 400)
    except Exception as exc:
        return error_response(f"服务器保存 PDF 失败：{exc}", 500)
    return jsonify({"ok": True, "job_id": job_id}), 201


@app.post("/process")
def process_pdf():
    cleanup_old_jobs()
    job_dir: Path | None = None
    preuploaded_job = bool(request.form.get("job_id", "").strip())
    try:
        job_id = request.form.get("job_id", "").strip()
        if job_id:
            if not valid_job_id(job_id):
                return error_response("上传任务不存在，请重新选择 PDF。", 400)
            job_dir = JOBS_DIR / job_id
            input_path = job_dir / "input.pdf"
            if not input_path.exists():
                return error_response("上传任务不存在，请重新选择 PDF。", 400)
        else:
            job_id, job_dir = save_uploaded_pdf(request.files.get("pdf_file"))
            input_path = job_dir / "input.pdf"

        output_path = job_dir / "bookmarked.pdf"
        command = build_command(input_path, output_path)
        write_json(
            job_dir / "command.json",
            {
                "command": command,
                "output_path": str(output_path),
            },
        )
        write_status(job_dir, state="queued", message="任务已提交，准备处理 PDF。", logs="")
        record_event("job_created", job_id=job_id, detail={"size": input_path.stat().st_size})
        start_worker(job_id)
    except FormError as exc:
        if job_dir is not None and not preuploaded_job:
            shutil.rmtree(job_dir, ignore_errors=True)
        return error_response(str(exc), 400)
    except Exception as exc:
        if job_dir is not None and not preuploaded_job:
            shutil.rmtree(job_dir, ignore_errors=True)
        return error_response(f"服务器处理异常：{exc}", 500)

    job_url = url_for("job_page", job_id=job_id)
    if is_json_request():
        return jsonify({"ok": True, "job_url": job_url}), 202
    return redirect(job_url, code=303)


@app.get("/jobs/<job_id>")
def job_page(job_id: str):
    job_dir = job_dir_for(job_id)
    if not (job_dir / "status.json").exists():
        abort(404)
    return render_template("job.html", job_id=job_id)


@app.get("/jobs/<job_id>/status")
def job_status(job_id: str):
    job_dir = job_dir_for(job_id)
    status = read_json(job_dir / "status.json")
    if not status:
        abort(404)
    if status.get("state") == "completed":
        status["download_url"] = url_for("download_pdf", job_id=job_id)
    return jsonify(status)


@app.get("/download/<job_id>")
def download_pdf(job_id: str):
    job_dir = job_dir_for(job_id)
    output_path = job_dir / "bookmarked.pdf"
    meta_path = job_dir / "meta.json"
    if not output_path.exists() or not meta_path.exists():
        abort(404)

    meta = read_json(meta_path, {})
    record_event("download", job_id=job_id)
    return send_file(output_path, as_attachment=True, download_name=meta.get("download_name", "bookmarked.pdf"))


@app.get("/healthz")
def healthz():
    return {"ok": True}


@app.errorhandler(RequestEntityTooLarge)
def handle_large_upload(_error):
    max_mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    return error_response(f"PDF 文件超过 {max_mb} MB 限制。", 413)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000)
