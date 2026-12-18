#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox
import tkinter as tk
from tkinter import ttk

from toc_review_dialog import ReviewDialog, format_pages


APP_VERSION = "1.1.2"
GITHUB_REPOSITORY = "PengJunjie20376178/pdf_bookmark"
UPDATE_MANIFEST_URL = f"https://raw.githubusercontent.com/{GITHUB_REPOSITORY}/master/updates/desktop.json"

TEXT = {
    "zh": {
        "language_name": "中文",
        "window_title": "PDF书签自动生成助手",
        "title": "PDF书签自动生成助手",
        "subtitle": "在本机识别目录，对照 PDF 校验书签后保存。",
        "language": "界面语言",
        "pdf_file": "PDF 文件",
        "choose_pdf": "选择 PDF",
        "toc_pages": "目录所在页",
        "toc_hint": "留空自动查找，或填 2-4,6",
        "page_offset": "页码偏移量",
        "offset_hint": "留空自动估算，可在校验时调整",
        "toc_layout": "目录格式",
        "auto": "自动",
        "double": "双栏",
        "single": "单栏",
        "output_mode": "输出方式",
        "new_pdf": "创建新的带书签 PDF",
        "inplace": "直接给原 PDF 创建新书签",
        "output_path": "保存位置",
        "choose_output": "选择位置",
        "run": "识别并校验书签",
        "check_update": "检查更新",
        "open_output": "打开输出文件",
        "open_folder": "打开所在文件夹",
        "log_title": "处理日志",
        "initial_status": "请选择 PDF 文件。",
        "pdf_selected": "PDF 已选择，可以开始识别。",
        "inplace_status": "保存时将确认是否替换原 PDF 的书签。",
        "running": "正在识别目录并准备校验。",
        "reviewing": "请在校验窗口核对书签和目标页。",
        "reselect": "请调整目录所在页，或留空重新自动查找。",
        "cancelled": "校验已取消，文件未修改。",
        "saving": "正在写入已校验的书签。",
        "done_new": "已创建新的 PDF，用时 {seconds:.1f} 秒。",
        "done_inplace": "已直接更新原 PDF，用时 {seconds:.1f} 秒。",
        "failed": "处理失败。",
        "error_prefix": "错误：",
        "missing_script": "找不到 add_pdf_bookmarks_from_toc.py，请把它放在软件目录或上一级目录。",
        "load_failed": "无法加载脚本：{path}",
        "select_pdf_first": "请选择 PDF 文件。",
        "pdf_not_found": "PDF 文件不存在。",
        "offset_int": "页码偏移量必须是整数。",
        "bad_layout": "目录格式不正确。",
        "confirm_inplace": "将替换此 PDF 原有的全部书签。确定写入吗？\n\n{path}",
        "same_output": "创建新 PDF 时，保存位置不能和原 PDF 相同。",
        "confirm_overwrite": "输出文件已存在，是否覆盖？\n\n{path}",
        "job_failed": "PDF 书签生成失败：\n{message}",
        "checking_update": "正在检查更新...",
        "no_update": "当前已经是最新版本。",
        "update_available": "发现新版本 {version}，是否现在下载并安装？\n\n{notes}",
        "downloading_update": "正在下载新版本 {version}...",
        "update_manifest_error": "更新清单中的版本、下载地址或 SHA256 无效。",
        "update_hash_error": "更新文件校验失败，请稍后重试。",
        "update_ready": "新版已下载，软件将关闭并完成更新。更新后会自动重新打开。",
        "update_downloaded": "新版已下载到：\n{path}",
        "update_error": "检查或下载更新失败：\n{message}",
        "filetypes_pdf": "PDF 文件",
        "filetypes_all": "所有文件",
        "save_title": "选择输出 PDF",
        "open_pdf_title": "选择 PDF 文件",
    },
    "en": {
        "language_name": "English",
        "window_title": "Bookmark Tool",
        "title": "Bookmark Tool",
        "subtitle": "Recognize the contents locally, then review bookmarks against the PDF before saving.",
        "language": "Language",
        "pdf_file": "PDF file",
        "choose_pdf": "Choose PDF",
        "toc_pages": "TOC pages",
        "toc_hint": "Leave blank to detect, or enter 2-4,6",
        "page_offset": "Page offset",
        "offset_hint": "Leave blank to estimate; adjust in review",
        "toc_layout": "TOC layout",
        "auto": "Auto",
        "double": "Double column",
        "single": "Single column",
        "output_mode": "Output mode",
        "new_pdf": "Create a new bookmarked PDF",
        "inplace": "Add bookmarks directly to original PDF",
        "output_path": "Save as",
        "choose_output": "Choose location",
        "run": "Recognize and Review",
        "check_update": "Check Updates",
        "open_output": "Open output",
        "open_folder": "Open folder",
        "log_title": "Processing log",
        "initial_status": "Choose a PDF file.",
        "pdf_selected": "PDF selected. Ready to recognize the contents.",
        "inplace_status": "You will be asked to confirm replacing the original bookmarks when saving.",
        "running": "Recognizing the contents and preparing the review.",
        "reviewing": "Review the bookmarks and their target pages.",
        "reselect": "Change the TOC pages, or leave blank to detect them again.",
        "cancelled": "Review cancelled. The files were not changed.",
        "saving": "Writing the reviewed bookmarks.",
        "done_new": "Created a new PDF in {seconds:.1f} seconds.",
        "done_inplace": "Updated the original PDF in {seconds:.1f} seconds.",
        "failed": "Processing failed.",
        "error_prefix": "Error:",
        "missing_script": "Cannot find add_pdf_bookmarks_from_toc.py. Put it in the app folder or the parent folder.",
        "load_failed": "Cannot load script: {path}",
        "select_pdf_first": "Choose a PDF file.",
        "pdf_not_found": "The PDF file does not exist.",
        "offset_int": "Page offset must be an integer.",
        "bad_layout": "Invalid TOC layout.",
        "confirm_inplace": "Replace all existing bookmarks in this PDF?\n\n{path}",
        "same_output": "When creating a new PDF, the output path cannot be the original PDF path.",
        "confirm_overwrite": "The output file already exists. Overwrite it?\n\n{path}",
        "job_failed": "PDF bookmark generation failed:\n{message}",
        "checking_update": "Checking for updates...",
        "no_update": "You are already using the latest version.",
        "update_available": "Version {version} is available. Download and install now?\n\n{notes}",
        "downloading_update": "Downloading version {version}...",
        "update_manifest_error": "Invalid version, download URL or SHA256 in the update manifest.",
        "update_hash_error": "Update file checksum failed. Please try again later.",
        "update_ready": "The new version has been downloaded. The app will close, update, and reopen.",
        "update_downloaded": "The new version was downloaded to:\n{path}",
        "update_error": "Update check or download failed:\n{message}",
        "filetypes_pdf": "PDF files",
        "filetypes_all": "All files",
        "save_title": "Choose output PDF",
        "open_pdf_title": "Choose PDF file",
    },
}


@dataclass(frozen=True)
class JobRequest:
    input_path: Path
    output_path: Path
    toc_pages: str | None
    page_offset: int | None
    toc_layout: str
    in_place: bool


def app_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_dir() -> Path:
    if hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS"))
    return app_base_dir()


def default_output_path(input_path: Path) -> Path:
    return input_path.with_name(f"{input_path.stem}_bookmarked.pdf")


def version_tuple(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def desktop_download_url(version: str) -> str:
    return f"https://github.com/{GITHUB_REPOSITORY}/releases/download/win-v{version}/PDFBookmarkAssistant.exe"


def valid_update_manifest(manifest: object) -> bool:
    if not isinstance(manifest, dict):
        return False
    version = manifest.get("version")
    sha256 = manifest.get("sha256")
    return (
        manifest.get("app") == "PDFBookmarkAssistant"
        and isinstance(version, str)
        and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) is not None
        and manifest.get("download_url") == desktop_download_url(version)
        and isinstance(sha256, str)
        and re.fullmatch(r"[a-fA-F0-9]{64}", sha256) is not None
    )


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ps_literal(value: Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def open_path(path: Path) -> None:
    if sys.platform.startswith("win"):
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class QueueWriter(io.TextIOBase):
    def __init__(self, events: "queue.Queue[tuple[str, object]]") -> None:
        super().__init__()
        self.events = events

    def writable(self) -> bool:
        return True

    def write(self, text: str) -> int:
        if text:
            self.events.put(("log", text))
        return len(text)

    def flush(self) -> None:
        return None


class PdfBookmarkApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.language_var = tk.StringVar(value="zh")
        self.pdf_var = tk.StringVar()
        self.toc_pages_var = tk.StringVar()
        self.page_offset_var = tk.StringVar()
        self.layout_var = tk.StringVar(value="auto")
        self.mode_var = tk.StringVar(value="new")
        self.output_var = tk.StringVar()
        self.status_var = tk.StringVar()

        self.events: "queue.Queue[tuple[str, object]]" = queue.Queue()
        self.worker: threading.Thread | None = None
        self.phase = "idle"
        self.review_dialog: ReviewDialog | None = None
        self.locked_controls: list[ttk.Widget] = []
        self.pending_update = None
        self.last_output: Path | None = None
        self.output_touched = False
        self.root_frame: ttk.Frame | None = None
        self.log_text: tk.Text | None = None
        self.run_button: ttk.Button | None = None
        self.open_button: ttk.Button | None = None
        self.folder_button: ttk.Button | None = None
        self.output_entry: ttk.Entry | None = None
        self.output_button: ttk.Button | None = None
        self.update_button: ttk.Button | None = None
        self.update_worker: threading.Thread | None = None

        self.geometry("920x680")
        self.minsize(790, 590)
        self.configure_style()
        self.rebuild_ui(reset_status=True)
        self.protocol("WM_DELETE_WINDOW", self.close_app)
        self.after(100, self.drain_events)
        self.after(1500, lambda: self.start_update_check(silent=True))

    def t(self, key: str, **kwargs: object) -> str:
        lang = self.language_var.get()
        value = TEXT.get(lang, TEXT["zh"]).get(key, TEXT["zh"].get(key, key))
        return value.format(**kwargs) if kwargs else value

    def dialog_title(self) -> str:
        return self.t("window_title")

    def configure_style(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        default_font = ("Microsoft YaHei UI", 10)
        heading_font = ("Microsoft YaHei UI", 18, "bold")
        self.option_add("*Font", default_font)
        style.configure("Title.TLabel", font=heading_font, foreground="#172033")
        style.configure("Hint.TLabel", foreground="#667085")
        style.configure("Status.TLabel", foreground="#172033")
        style.configure("Primary.TButton", padding=(14, 8))
        style.configure("Danger.TRadiobutton", foreground="#b42318")

    def rebuild_ui(self, *, reset_status: bool = False) -> None:
        if self.root_frame is not None:
            self.root_frame.destroy()

        self.title(self.t("window_title"))
        if reset_status or not self.status_var.get():
            self.status_var.set(self.t("initial_status"))

        root = ttk.Frame(self, padding=22)
        self.root_frame = root
        root.grid(row=0, column=0, sticky="nsew")
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        root.columnconfigure(0, weight=1)
        root.rowconfigure(7, weight=1)

        header = ttk.Frame(root)
        header.grid(row=0, column=0, sticky="ew")
        header.columnconfigure(0, weight=1)
        ttk.Label(header, text=f"{self.t('title')} v{APP_VERSION}", style="Title.TLabel").grid(row=0, column=0, sticky="w")

        lang_box = ttk.Frame(header)
        lang_box.grid(row=0, column=1, sticky="e")
        ttk.Label(lang_box, text=self.t("language"), style="Hint.TLabel").grid(row=0, column=0, padx=(0, 8))
        language_select = ttk.Combobox(
            lang_box,
            textvariable=self.language_var,
            state="readonly",
            width=10,
            values=("zh", "en"),
        )
        language_select.grid(row=0, column=1)
        language_select.bind("<<ComboboxSelected>>", lambda _event: self.on_language_changed())

        ttk.Label(root, text=self.t("subtitle"), style="Hint.TLabel").grid(row=1, column=0, sticky="w", pady=(6, 18))

        form = ttk.Frame(root)
        form.grid(row=2, column=0, sticky="ew")
        form.columnconfigure(1, weight=1)

        ttk.Label(form, text=self.t("pdf_file")).grid(row=0, column=0, sticky="w", padx=(0, 10), pady=6)
        ttk.Entry(form, textvariable=self.pdf_var).grid(row=0, column=1, sticky="ew", pady=6)
        ttk.Button(form, text=self.t("choose_pdf"), command=self.choose_pdf).grid(row=0, column=2, sticky="e", padx=(10, 0), pady=6)

        ttk.Label(form, text=self.t("toc_pages")).grid(row=1, column=0, sticky="w", padx=(0, 10), pady=6)
        self.toc_pages_entry = ttk.Entry(form, textvariable=self.toc_pages_var)
        self.toc_pages_entry.grid(row=1, column=1, sticky="ew", pady=6)
        ttk.Label(form, text=self.t("toc_hint"), style="Hint.TLabel").grid(row=1, column=2, sticky="w", padx=(10, 0), pady=6)

        ttk.Label(form, text=self.t("page_offset")).grid(row=2, column=0, sticky="w", padx=(0, 10), pady=6)
        ttk.Entry(form, textvariable=self.page_offset_var, width=18).grid(row=2, column=1, sticky="w", pady=6)
        ttk.Label(form, text=self.t("offset_hint"), style="Hint.TLabel").grid(row=2, column=2, sticky="w", padx=(10, 0), pady=6)

        layout_frame = ttk.Frame(form)
        layout_frame.grid(row=3, column=1, sticky="w", pady=6)
        ttk.Label(form, text=self.t("toc_layout")).grid(row=3, column=0, sticky="w", padx=(0, 10), pady=6)
        for column, layout in enumerate(("auto", "single", "double")):
            ttk.Radiobutton(layout_frame, text=self.t(layout), variable=self.layout_var, value=layout).grid(row=0, column=column, padx=(0, 12))

        mode_frame = ttk.Frame(form)
        mode_frame.grid(row=4, column=1, columnspan=2, sticky="w", pady=6)
        ttk.Label(form, text=self.t("output_mode")).grid(row=4, column=0, sticky="w", padx=(0, 10), pady=6)
        ttk.Radiobutton(mode_frame, text=self.t("new_pdf"), variable=self.mode_var, value="new", command=self.on_mode_changed).grid(
            row=0, column=0, padx=(0, 18)
        )
        ttk.Radiobutton(
            mode_frame,
            text=self.t("inplace"),
            variable=self.mode_var,
            value="inplace",
            style="Danger.TRadiobutton",
            command=self.on_mode_changed,
        ).grid(row=0, column=1)

        ttk.Label(form, text=self.t("output_path")).grid(row=5, column=0, sticky="w", padx=(0, 10), pady=6)
        self.output_entry = ttk.Entry(form, textvariable=self.output_var)
        self.output_entry.grid(row=5, column=1, sticky="ew", pady=6)
        self.output_entry.bind("<KeyRelease>", lambda _event: setattr(self, "output_touched", True))
        self.output_button = ttk.Button(form, text=self.t("choose_output"), command=self.choose_output)
        self.output_button.grid(row=5, column=2, sticky="e", padx=(10, 0), pady=6)

        action_frame = ttk.Frame(root)
        action_frame.grid(row=3, column=0, sticky="ew", pady=(18, 12))
        self.run_button = ttk.Button(action_frame, text=self.t("run"), style="Primary.TButton", command=self.start_processing)
        self.run_button.grid(row=0, column=0, sticky="w")
        self.update_button = ttk.Button(action_frame, text=self.t("check_update"), command=lambda: self.start_update_check(silent=False))
        self.update_button.grid(row=0, column=1, padx=(10, 0))
        self.open_button = ttk.Button(action_frame, text=self.t("open_output"), command=self.open_output, state="disabled")
        self.open_button.grid(row=0, column=2, padx=(10, 0))
        self.folder_button = ttk.Button(action_frame, text=self.t("open_folder"), command=self.open_output_folder, state="disabled")
        self.folder_button.grid(row=0, column=3, padx=(10, 0))

        status_box = ttk.Frame(root, padding=(12, 10))
        status_box.grid(row=4, column=0, sticky="ew")
        status_box.columnconfigure(0, weight=1)
        ttk.Label(status_box, textvariable=self.status_var, style="Status.TLabel").grid(row=0, column=0, sticky="w")

        ttk.Label(root, text=self.t("log_title"), style="Hint.TLabel").grid(row=5, column=0, sticky="w", pady=(16, 6))
        log_frame = ttk.Frame(root)
        log_frame.grid(row=7, column=0, sticky="nsew")
        log_frame.columnconfigure(0, weight=1)
        log_frame.rowconfigure(0, weight=1)
        self.log_text = tk.Text(log_frame, height=14, wrap="word", borderwidth=1, relief="solid")
        self.log_text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.log_text.configure(yscrollcommand=scrollbar.set)

        if self.last_output and self.last_output.exists():
            self.open_button.configure(state="normal")
            self.folder_button.configure(state="normal")
        self.on_mode_changed(update_status=False)

    def on_language_changed(self) -> None:
        old_status = self.status_var.get()
        self.rebuild_ui(reset_status=False)
        if old_status:
            self.status_var.set(old_status)

    def find_bookmarker_script(self) -> Path:
        candidates = [
            resource_dir() / "add_pdf_bookmarks_from_toc.py",
            app_base_dir() / "add_pdf_bookmarks_from_toc.py",
            app_base_dir().parent / "add_pdf_bookmarks_from_toc.py",
        ]
        for path in candidates:
            if path.exists():
                return path
        raise FileNotFoundError(self.t("missing_script"))

    def load_bookmarker_module(self):
        script_path = self.find_bookmarker_script()
        module_name = "_pdf_bookmark_core"
        spec = importlib.util.spec_from_file_location(module_name, script_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(self.t("load_failed", path=script_path))
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
        return module

    def choose_pdf(self) -> None:
        path = filedialog.askopenfilename(
            title=self.t("open_pdf_title"),
            filetypes=[(self.t("filetypes_pdf"), "*.pdf"), (self.t("filetypes_all"), "*.*")],
        )
        if not path:
            return
        self.pdf_var.set(path)
        self.output_touched = False
        if self.mode_var.get() == "new":
            self.output_var.set(str(default_output_path(Path(path))))
        self.status_var.set(self.t("pdf_selected"))

    def choose_output(self) -> None:
        initial = self.output_var.get().strip()
        input_path = Path(self.pdf_var.get().strip()) if self.pdf_var.get().strip() else None
        if not initial and input_path:
            initial = str(default_output_path(input_path))
        path = filedialog.asksaveasfilename(
            title=self.t("save_title"),
            defaultextension=".pdf",
            confirmoverwrite=False,
            initialfile=Path(initial).name if initial else "bookmarked.pdf",
            initialdir=str(Path(initial).parent) if initial else None,
            filetypes=[(self.t("filetypes_pdf"), "*.pdf"), (self.t("filetypes_all"), "*.*")],
        )
        if not path:
            return
        self.output_touched = True
        self.output_var.set(path)

    def on_mode_changed(self, *, update_status: bool = True) -> None:
        is_new = self.mode_var.get() == "new"
        state = "normal" if is_new else "disabled"
        if self.output_entry is not None:
            self.output_entry.configure(state=state)
        if self.output_button is not None:
            self.output_button.configure(state=state)
        if is_new and self.pdf_var.get().strip() and not self.output_touched:
            self.output_var.set(str(default_output_path(Path(self.pdf_var.get().strip()))))
        if update_status and not is_new:
            self.status_var.set(self.t("inplace_status"))

    def append_log(self, text: str) -> None:
        if self.log_text is None:
            return
        self.log_text.insert("end", text)
        self.log_text.see("end")

    def clear_log(self) -> None:
        if self.log_text is not None:
            self.log_text.delete("1.0", "end")

    def validate_inputs(self) -> JobRequest | None:
        pdf_text = self.pdf_var.get().strip().strip('"')
        if not pdf_text:
            messagebox.showerror(self.dialog_title(), self.t("select_pdf_first"))
            return None
        input_path = Path(pdf_text).expanduser().resolve()
        if not input_path.exists() or not input_path.is_file():
            messagebox.showerror(self.dialog_title(), self.t("pdf_not_found"))
            return None
        if input_path.suffix.lower() != ".pdf":
            messagebox.showerror(self.dialog_title(), self.t("select_pdf_first"))
            return None

        toc_pages = self.toc_pages_var.get().strip() or None

        offset_text = self.page_offset_var.get().strip()
        page_offset: int | None = None
        if offset_text:
            try:
                page_offset = int(offset_text)
            except ValueError:
                messagebox.showerror(self.dialog_title(), self.t("offset_int"))
                return None

        toc_layout = self.layout_var.get() or "auto"
        if toc_layout not in {"auto", "double", "single"}:
            messagebox.showerror(self.dialog_title(), self.t("bad_layout"))
            return None

        in_place = self.mode_var.get() == "inplace"
        if in_place:
            output_path = input_path
        else:
            output_text = self.output_var.get().strip().strip('"')
            output_path = Path(output_text).expanduser().resolve() if output_text else default_output_path(input_path)
            if output_path == input_path or (output_path.exists() and output_path.samefile(input_path)):
                messagebox.showerror(self.dialog_title(), self.t("same_output"))
                return None

        return JobRequest(input_path, output_path, toc_pages, page_offset, toc_layout, in_place)

    def start_update_check(self, *, silent: bool) -> None:
        if self.update_worker and self.update_worker.is_alive():
            return
        if not silent:
            self.status_var.set(self.t("checking_update"))
        self.update_worker = threading.Thread(target=self.check_update_worker, args=(silent,), daemon=True)
        self.update_worker.start()

    def check_update_worker(self, silent: bool) -> None:
        try:
            with urllib.request.urlopen(UPDATE_MANIFEST_URL, timeout=12) as response:
                manifest = json.loads(response.read().decode("utf-8"))
            if not valid_update_manifest(manifest):
                raise ValueError(self.t("update_manifest_error"))
            if version_tuple(manifest["version"]) > version_tuple(APP_VERSION):
                self.events.put(("update_available", manifest))
            else:
                self.events.put(("update_none", silent))
        except Exception as exc:
            self.events.put(("update_error", (silent, str(exc))))

    def start_update_download(self, manifest: dict[str, object]) -> None:
        version = str(manifest["version"])
        self.status_var.set(self.t("downloading_update", version=version))
        self.update_worker = threading.Thread(target=self.download_update_worker, args=(manifest,), daemon=True)
        self.update_worker.start()

    def download_update_worker(self, manifest: dict[str, object]) -> None:
        try:
            version = str(manifest["version"])
            download_url = str(manifest["download_url"])
            expected_sha = str(manifest["sha256"]).lower()
            target = Path(sys.executable).resolve() if getattr(sys, "frozen", False) else None
            temp_exe = Path(tempfile.gettempdir()) / f"PDFBookmarkAssistant-{version}.exe"

            with urllib.request.urlopen(download_url, timeout=60) as response, temp_exe.open("wb") as file:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    file.write(chunk)

            actual_sha = sha256_file(temp_exe)
            if actual_sha != expected_sha:
                temp_exe.unlink(missing_ok=True)
                raise RuntimeError(self.t("update_hash_error"))

            if target is None:
                self.events.put(("update_downloaded", temp_exe))
                return

            script = self.write_update_script(temp_exe, target)
            self.events.put(("update_ready", (script, version)))
        except Exception as exc:
            self.events.put(("update_error", (False, str(exc))))

    def write_update_script(self, new_exe: Path, target_exe: Path) -> Path:
        script = Path(tempfile.gettempdir()) / "PDFBookmarkAssistant-update.ps1"
        content = f"""
$ErrorActionPreference = "Stop"
$NewExe = {ps_literal(new_exe)}
$TargetExe = {ps_literal(target_exe)}
Start-Sleep -Seconds 2
for ($i = 0; $i -lt 60; $i++) {{
    try {{
        Copy-Item -LiteralPath $NewExe -Destination $TargetExe -Force
        Remove-Item -LiteralPath $NewExe -Force -ErrorAction SilentlyContinue
        Start-Process -FilePath $TargetExe
        break
    }}
    catch {{
        Start-Sleep -Seconds 1
    }}
}}
Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
"""
        script.write_text(content, encoding="utf-8-sig")
        return script

    def start_processing(self) -> None:
        if self.phase != "idle":
            return
        request = self.validate_inputs()
        if request is None:
            return
        try:
            bookmarker = self.load_bookmarker_module()
        except (Exception, SystemExit) as exc:
            messagebox.showerror(self.dialog_title(), self.t("job_failed", message=exc))
            return

        self.clear_log()
        self.phase = "recognizing"
        self.lock_form(self.root_frame)
        self.status_var.set(self.t("running"))
        self.worker = threading.Thread(target=self.run_bookmark_job, args=(request, bookmarker), daemon=True)
        self.worker.start()

    def lock_form(self, container: tk.Widget) -> None:
        for widget in container.winfo_children():
            if isinstance(widget, (ttk.Button, ttk.Entry, ttk.Radiobutton)):
                if not widget.instate(("disabled",)):
                    widget.state(("disabled",))
                    self.locked_controls.append(widget)
            else:
                self.lock_form(widget)

    def finish_review(self) -> None:
        if self.review_dialog is not None:
            self.review_dialog.destroy()
            self.review_dialog = None
        self.phase = "idle"
        for widget in self.locked_controls:
            widget.state(("!disabled",))
        self.locked_controls.clear()
        if self.pending_update is not None:
            self.events.put(self.pending_update)
            self.pending_update = None

    def close_app(self) -> None:
        if self.phase == "saving":
            self.bell()
            return
        self.destroy()

    def run_bookmark_job(self, request: JobRequest, bookmarker) -> None:
        writer = QueueWriter(self.events)
        try:
            with contextlib.redirect_stdout(writer), contextlib.redirect_stderr(writer):
                preview = bookmarker.preview_bookmarks(
                    request.input_path,
                    toc_pages_spec=request.toc_pages,
                    page_offset=request.page_offset,
                    toc_layout=request.toc_layout,
                    use_ocr=True,
                    ocr_scale=3.0,
                    scan_first=20,
                )
            self.events.put(("preview", (request, bookmarker, preview)))
        except (Exception, SystemExit) as exc:
            self.events.put(("error", str(exc)))

    def show_review(self, request: JobRequest, bookmarker, preview) -> None:
        self.phase = "review"
        self.status_var.set(self.t("reviewing"))
        self.review_dialog = ReviewDialog(
            self, bookmarker, preview, request.input_path, request.output_path, self.language_var.get(),
            on_save=lambda toc: self.confirm_write(request, bookmarker, preview, toc),
            on_cancel=self.cancel_review,
            on_reselect=lambda: self.reselect_pages(preview.toc_pages),
        )

    def cancel_review(self) -> None:
        self.finish_review()
        self.status_var.set(self.t("cancelled"))

    def reselect_pages(self, pages: list[int]) -> None:
        self.finish_review()
        self.toc_pages_var.set(format_pages(pages))
        self.toc_pages_entry.focus_set()
        self.toc_pages_entry.selection_range(0, "end")
        self.status_var.set(self.t("reselect"))

    def confirm_write(self, request: JobRequest, bookmarker, preview, toc: list) -> None:
        if self.phase != "review" or self.review_dialog is None:
            return
        dialog = self.review_dialog
        if request.in_place:
            prompt = self.t("confirm_inplace", path=request.input_path)
        elif request.output_path.exists():
            if request.output_path.samefile(request.input_path):
                messagebox.showerror(self.dialog_title(), self.t("same_output"), parent=dialog)
                return
            prompt = self.t("confirm_overwrite", path=request.output_path)
        else:
            prompt = None
        if prompt and not messagebox.askyesno(self.dialog_title(), prompt, parent=dialog):
            return
        self.phase = "saving"
        dialog.hide_for_write()
        self.status_var.set(self.t("saving"))
        self.worker = threading.Thread(
            target=self.write_bookmark_job, args=(request, bookmarker, preview.source_stamp, toc), daemon=False
        )
        self.worker.start()

    def write_bookmark_job(self, request: JobRequest, bookmarker, stamp, toc: list) -> None:
        started = time.perf_counter()
        try:
            request.output_path.parent.mkdir(parents=True, exist_ok=True)
            bookmarker.save_reviewed_bookmarks(request.input_path, request.output_path, toc, expected_stamp=stamp)
            elapsed = time.perf_counter() - started
            self.events.put(("done", (request.output_path, elapsed, request.in_place)))
        except (Exception, SystemExit) as exc:
            self.events.put(("error", str(exc)))

    def drain_events(self) -> None:
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind in ("update_available", "update_ready") and self.phase != "idle":
                    self.pending_update = (kind, payload)
                    continue
                if kind == "log":
                    self.append_log(str(payload))
                elif kind == "preview":
                    self.show_review(*payload)
                elif kind == "done":
                    output_path, elapsed, in_place = payload  # type: ignore[misc]
                    self.finish_review()
                    self.last_output = Path(output_path)
                    key = "done_inplace" if in_place else "done_new"
                    self.status_var.set(self.t(key, seconds=elapsed))
                    if self.open_button is not None:
                        self.open_button.configure(state="normal")
                    if self.folder_button is not None:
                        self.folder_button.configure(state="normal")
                elif kind == "error":
                    if self.phase == "saving" and self.review_dialog is not None:
                        self.phase = "review"
                        self.review_dialog.restore_after_error()
                    else:
                        self.finish_review()
                    self.status_var.set(self.t("failed"))
                    self.append_log(f"\n{self.t('error_prefix')} {payload}\n")
                    messagebox.showerror(self.dialog_title(), self.t("job_failed", message=payload), parent=self.review_dialog or self)
                elif kind == "update_available":
                    manifest = payload  # type: ignore[assignment]
                    version = str(manifest.get("version", ""))  # type: ignore[union-attr]
                    notes = str(manifest.get("notes", ""))  # type: ignore[union-attr]
                    if messagebox.askyesno(self.dialog_title(), self.t("update_available", version=version, notes=notes)):
                        self.start_update_download(manifest)  # type: ignore[arg-type]
                    else:
                        self.status_var.set(self.t("initial_status"))
                elif kind == "update_none":
                    silent = bool(payload)
                    if not silent:
                        self.status_var.set(self.t("no_update"))
                        messagebox.showinfo(self.dialog_title(), self.t("no_update"))
                elif kind == "update_error":
                    silent, message = payload  # type: ignore[misc]
                    if not silent:
                        self.status_var.set(self.t("failed"))
                        messagebox.showerror(self.dialog_title(), self.t("update_error", message=message))
                elif kind == "update_downloaded":
                    self.status_var.set(self.t("update_downloaded", path=payload))
                    messagebox.showinfo(self.dialog_title(), self.t("update_downloaded", path=payload))
                elif kind == "update_ready":
                    script, _version = payload  # type: ignore[misc]
                    messagebox.showinfo(self.dialog_title(), self.t("update_ready"))
                    subprocess.Popen(
                        ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform.startswith("win") else 0,
                    )
                    self.destroy()
        except queue.Empty:
            pass
        self.after(100, self.drain_events)

    def open_output(self) -> None:
        if self.last_output and self.last_output.exists():
            open_path(self.last_output)

    def open_output_folder(self) -> None:
        if self.last_output:
            folder = self.last_output.parent
            if folder.exists():
                open_path(folder)


def main() -> int:
    app = PdfBookmarkApp()
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
