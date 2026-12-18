from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass, replace
from pathlib import Path
from tkinter import messagebox, ttk


LABELS = {
    "title": ("校验 PDF 书签", "Review PDF bookmarks"),
    "toc_pages": ("目录所在页", "TOC pages"),
    "none": ("未找到", "Not found"),
    "reselect": ("重新选择目录页", "Reselect TOC pages"),
    "offset": ("页码偏移量", "Page offset"),
    "count": ("{n} 条书签", "{n} bookmarks"),
    "level": ("层级", "Level"),
    "title_col": ("标题", "Title"),
    "printed": ("印刷页", "Printed page"),
    "actual": ("PDF 页", "PDF page"),
    "fixed": ("固定 PDF 页", "Fixed PDF page"),
    "pin": ("固定", "fixed"),
    "new": ("添加", "Add"),
    "delete": ("删除", "Delete"),
    "up": ("上移", "Move up"),
    "down": ("下移", "Move down"),
    "hint": ("PDF 页 = 印刷页 + 偏移量。前言等条目可直接填固定 PDF 页。",
             "PDF page = printed page + offset. For front matter, enter a fixed PDF page."),
    "empty": ("未识别出条目。可以添加书签，也可以重新选择目录页。", "No entries found. Add a bookmark or reselect the TOC pages."),
    "source": ("目录原页", "Contents page"),
    "target": ("书签目标页", "Bookmark target"),
    "checked_pages": ("逐页核对共 {n} 页，待核对 {warnings} 页", "Page checks: {n} TOC pages, {warnings} flagged"),
    "next_warning": ("查看待核对页", "Show flagged page"),
    "page_counts": ("PDF 第 {page} 页   文字解析 {native} 条   整页 OCR {ocr}   补入 {added} 条",
                    "PDF page {page}   Text entries {native}   Full-page OCR {ocr}   Entries added {added}"),
    "ocr_count": ("{n} 条", "{n}"),
    "ocr_not_run": ("未执行", "not run"),
    "page_clear": ("本页未标记问题", "No issues flagged on this page"),
    "page_flagged": ("待核对：{issues}", "Review needed: {issues}"),
    "outside_toc": ("PDF 第 {page} 页不在本次核对的目录页中", "PDF page {page} is outside the checked TOC pages"),
    "unmatched_native": ("部分文字条目未匹配", "Some text entries could not be matched"),
    "ocr_added": ("请对照原页确认 OCR 补入的条目", "Check the entries added by OCR against the original page"),
    "page_conflict": ("识别出的页码不一致", "Page numbers disagree"),
    "unreadable_rows": ("疑似有目录行漏读，请对照原页", "Possible missing entries. Check the original page"),
    "ocr_unavailable": ("整页 OCR 不可用", "Full-page OCR was unavailable"),
    "unchecked": ("本页未完成交叉核对", "This page was not cross-checked"),
    "no_entries": ("未识别到目录条目", "No TOC entries found"),
    "title_conflict": ("对应条目的标题不一致", "Titles disagree for matched entries"),
    "page": ("PDF 页", "PDF page"),
    "previous": ("上一页", "Previous"),
    "next": ("下一页", "Next"),
    "zoom": ("放大", "Zoom in"),
    "target_hint": ("选中书签后，这里显示对应的 PDF 页。", "Select a bookmark to see its PDF page."),
    "page_error": ("此页暂时无法显示", "Page preview unavailable"),
    "bad_page": ("请输入 1 至 {n} 之间的 PDF 页码。", "Enter a PDF page between 1 and {n}."),
    "save": ("确认写入书签", "Save bookmarks"),
    "cancel": ("取消", "Cancel"),
    "save_as": ("写入", "Save to"),
    "bad_number": ("第 {row} 条书签的“{field}”需要填写整数。", 'Enter an integer for "{field}" in bookmark {row}.'),
    "bad_printed": ("第 {row} 条的印刷页可填 1、2 或 i、ii 等页码。", "Enter a decimal or Roman printed page in bookmark {row}."),
    "bad_offset": ("页码偏移量需要填写整数。", "Enter an integer for the page offset."),
    "discard": ("将放弃本次校验的修改，重新选择目录页吗？", "Discard these edits and reselect the TOC pages?"),
}


def format_pages(pages: list[int]) -> str:
    ranges = []
    ordered = sorted(set(pages))
    if ordered:
        start = end = ordered[0]
        for page in ordered[1:]:
            if page == end + 1:
                end = page
                continue
            ranges.append(str(start) if start == end else f"{start}-{end}")
            start = end = page
        ranges.append(str(start) if start == end else f"{start}-{end}")
    return ",".join(ranges)


@dataclass
class RowDraft:
    level: str = "1"
    title: str = ""
    printed: str = ""
    fixed: str = ""
    original: object | None = None

    @classmethod
    def from_row(cls, row):
        return cls(str(row.level), row.title, "" if row.printed_page is None else str(row.printed_page),
                   "" if row.pdf_page is None else str(row.pdf_page), row)

    def target(self, offset: str, parse_printed) -> int | None:
        try:
            if self.fixed.strip():
                return int(self.fixed)
            printed = parse_printed(self.printed)
            return None if printed is None else printed + int(offset)
        except ValueError:
            return None

    def to_row(self, bookmarker, number: int, translate):
        def integer(text: str, key: str, *, optional: bool = True):
            if optional and not text.strip():
                return None
            try:
                return int(text)
            except ValueError:
                raise ValueError(translate("bad_number", row=number, field=translate(key))) from None

        printed = bookmarker.page_token_to_int(self.printed)
        if self.printed.strip() and printed is None:
            raise ValueError(translate("bad_printed", row=number))
        values = dict(level=integer(self.level, "level", optional=False), title=self.title.strip(),
                      printed_page=printed, pdf_page=integer(self.fixed, "fixed"))
        if self.original is not None:
            return replace(self.original, **values)
        return bookmarker.BookmarkRow(**values)


class PagePane(ttk.Frame):
    def __init__(self, parent, dialog: ReviewDialog, *, source=False):
        super().__init__(parent, padding=5)
        self.dialog = dialog
        self.page: int | None = None
        self.point: tuple[float, float] | None = None
        self.page_var = tk.StringVar(self)
        self.zoom = tk.BooleanVar(self, False)
        self.image = None
        self.pending = None
        self.show_checks = source and bool(dialog.page_checks)
        self.columnconfigure(0, weight=1)
        canvas_row = 2 if self.show_checks else 1
        self.rowconfigure(canvas_row, weight=1)

        bar = ttk.Frame(self)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 5))
        self.prev_button = ttk.Button(bar, text=dialog.t("previous"), command=lambda: self.step(-1))
        self.prev_button.pack(side="left")
        if self.show_checks:
            page_entry = ttk.Combobox(bar, width=6, justify="center", textvariable=self.page_var,
                                      values=tuple(dialog.page_checks))
            page_entry.bind("<<ComboboxSelected>>", self.jump)
        else:
            page_entry = ttk.Entry(bar, width=5, justify="center", textvariable=self.page_var)
        page_entry.pack(side="left", padx=(5, 2))
        page_entry.bind("<Return>", self.jump)
        ttk.Label(bar, text=f"/ {dialog.preview.page_count}").pack(side="left", padx=(0, 5))
        self.next_button = ttk.Button(bar, text=dialog.t("next"), command=lambda: self.step(1))
        self.next_button.pack(side="left")
        ttk.Checkbutton(bar, text=dialog.t("zoom"), variable=self.zoom, command=self.schedule_render).pack(side="right")

        if self.show_checks:
            details = ttk.Frame(self)
            details.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 6))
            self.counts_label = ttk.Label(details, wraplength=360)
            self.counts_label.pack(anchor="w")
            self.issues_label = ttk.Label(details, wraplength=360)
            self.issues_label.pack(anchor="w")
            details.bind("<Configure>", self.wrap_checks)

        self.canvas = tk.Canvas(self, width=120, height=140, background="#e5e7eb", highlightthickness=0)
        self.canvas.grid(row=canvas_row, column=0, sticky="nsew")
        vscroll = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        vscroll.grid(row=canvas_row, column=1, sticky="ns")
        hscroll = ttk.Scrollbar(self, orient="horizontal", command=self.canvas.xview)
        hscroll.grid(row=canvas_row + 1, column=0, sticky="ew")
        self.canvas.configure(xscrollcommand=hscroll.set, yscrollcommand=vscroll.set)
        self.canvas.bind("<Configure>", self.schedule_render)
        self.canvas.bind("<Map>", self.schedule_render)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-int(e.delta / 120), "units"))

    def set_page(self, number: int | None, point: tuple[float, float] | None = None) -> None:
        previous = self.page, self.point
        self.page = number if number is not None and 1 <= number <= self.dialog.preview.page_count else None
        self.point = point if self.page is not None else None
        self.page_var.set("" if self.page is None else str(self.page))
        self.prev_button.state(["!disabled"] if self.page and self.page > 1 else ["disabled"])
        self.next_button.state(["!disabled"] if self.page and self.page < self.dialog.preview.page_count else ["disabled"])
        if self.show_checks:
            self.update_check()
        if previous != (self.page, self.point) or self.image is None:
            self.canvas.xview_moveto(0)
            self.canvas.yview_moveto(0)
            self.schedule_render()

    def wrap_checks(self, event):
        for label in (self.counts_label, self.issues_label):
            label.configure(wraplength=max(120, event.width - 6))

    def update_check(self):
        t = self.dialog.t
        check = self.dialog.page_checks.get(self.page)
        if check is None:
            self.counts_label.configure(text=t("outside_toc", page=self.page) if self.page else "")
            self.issues_label.configure(text="")
            return
        ocr = t("ocr_not_run") if check.ocr_count is None else t("ocr_count", n=check.ocr_count)
        self.counts_label.configure(text=t("page_counts", page=check.page, native=check.native_count,
                                           ocr=ocr, added=check.added))
        if check.issues:
            reasons = " · ".join(t(code) for code in check.issues)
            self.issues_label.configure(text=t("page_flagged", issues=reasons), foreground="#a23217")
        else:
            self.issues_label.configure(text=t("page_clear"), foreground="#52635d")

    def step(self, delta: int) -> None:
        if self.page is not None:
            self.set_page(max(1, min(self.dialog.preview.page_count, self.page + delta)))

    def jump(self, _event=None) -> str:
        text = self.page_var.get().strip()
        try:
            number = int(text)
        except ValueError:
            number = 0
        if 1 <= number <= self.dialog.preview.page_count:
            self.set_page(number)
        else:
            self.page_var.set(str(self.page) if self.page else "")
            messagebox.showerror(self.dialog.title(), self.dialog.t("bad_page", n=self.dialog.preview.page_count), parent=self.dialog)
        return "break"

    def schedule_render(self, _event=None) -> None:
        if self.pending is not None:
            self.after_cancel(self.pending)
        self.pending = self.after(80, self.render)

    def render(self) -> None:
        self.pending = None
        if not self.canvas.winfo_ismapped():
            return
        canvas = self.canvas
        width, height = canvas.winfo_width(), canvas.winfo_height()
        canvas.delete("all")
        self.image = None
        if self.page is None:
            canvas.configure(scrollregion=(0, 0, width, height))
            canvas.create_text(width / 2, height / 2, text=self.dialog.t("target_hint"), width=max(80, width - 24))
            return
        try:
            pdf = self.dialog.document()
            page = pdf.load_page(self.page - 1)
            zoom = 1.8 if self.zoom.get() else 1
            scale = min(max(1, width - 12) / page.rect.width, max(1, height - 12) / page.rect.height) * zoom
            scale = min(scale, 2800 / max(page.rect.width, page.rect.height))
            fitz = self.dialog.bookmarker.pymupdf
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
            self.image = tk.PhotoImage(master=canvas, data=pix.tobytes("ppm"), format="PPM")
        except (OSError, ValueError, RuntimeError, IndexError, tk.TclError) as exc:
            canvas.configure(scrollregion=(0, 0, width, height))
            canvas.create_text(width / 2, height / 2, text=f"{self.dialog.t('page_error')}\n{exc}", width=max(80, width - 24))
            return
        area_w, area_h = max(width, self.image.width() + 12), max(height, self.image.height() + 12)
        canvas.configure(scrollregion=(0, 0, area_w, area_h))
        canvas.create_image(area_w / 2, area_h / 2, image=self.image)
        if self.point is not None:
            left, top = (area_w - self.image.width()) / 2, (area_h - self.image.height()) / 2
            x, y = self.point
            if 0 <= x <= page.rect.width and 0 <= y <= page.rect.height:
                x, y = left + x * scale, top + y * scale
                canvas.create_polygon(x - 5, y - 4, x + 3, y, x - 5, y + 4, fill="#bf341e", outline="#ffffff")
                canvas.create_line(x + 4, y, min(left + self.image.width(), x + 35), y, fill="#bf341e", width=2)
                if self.zoom.get():
                    canvas.yview_moveto(max(0, (y - height / 3) / area_h))
                    canvas.xview_moveto(max(0, (x - width / 3) / area_w))

    def destroy(self):
        if self.pending is not None:
            self.after_cancel(self.pending)
        super().destroy()


class ReviewDialog(tk.Toplevel):
    def __init__(self, parent, bookmarker, preview, input_path: Path, output_path: Path, language: str,
                 *, on_save, on_cancel, on_reselect):
        super().__init__(parent)
        self.bookmarker = bookmarker
        self.preview = preview
        self.page_checks = {check.page: check for check in getattr(preview, "page_checks", ())}
        self.flagged_pages = sorted(page for page, check in self.page_checks.items() if check.issues)
        self.input_path = input_path
        self.language = language
        self.on_save = on_save
        self.on_reselect = on_reselect
        self.pdf = None
        self.drafts: dict[str, RowDraft] = {}
        self.current: str | None = None
        self.edit_vars = {key: tk.StringVar(self) for key in ("level", "title", "printed", "fixed")}
        self.offset = tk.StringVar(self, value=str(preview.page_offset))
        self.count = tk.StringVar(self)
        self.hint = tk.StringVar(self)
        self.loading = False
        self.dirty = False
        self.title(f"{self.t('title')} | {input_path.name}")
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", on_cancel)
        self.bind("<Escape>", lambda _event: on_cancel())
        width = min(1420, self.winfo_screenwidth() - 40)
        height = min(820, self.winfo_screenheight() - 90)
        self.geometry(f"{width}x{height}")
        self.minsize(min(780, width), min(510, height))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)

        toolbar = ttk.Frame(self, padding=(12, 10, 12, 5))
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.columnconfigure(0, weight=1)
        pages = format_pages(preview.toc_pages) or self.t("none")
        ttk.Label(toolbar, text=f"{self.t('toc_pages')}: {pages}", wraplength=300).grid(row=0, column=0, sticky="w")
        ttk.Button(toolbar, text=self.t("reselect"), command=self.reselect).grid(row=0, column=1, padx=(5, 16))
        ttk.Label(toolbar, text=self.t("offset")).grid(row=0, column=2)
        self.offset_entry = ttk.Entry(toolbar, textvariable=self.offset, width=6)
        self.offset_entry.grid(row=0, column=3, padx=(5, 0))
        if self.page_checks:
            summary = self.t("checked_pages", n=len(self.page_checks), warnings=len(self.flagged_pages))
            self.check_summary = ttk.Label(toolbar, text=summary, foreground="#a23217" if self.flagged_pages else "#52635d")
            self.check_summary.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 0))
            if self.flagged_pages:
                ttk.Button(toolbar, text=self.t("next_warning"), command=self.show_flagged_page).grid(
                    row=1, column=2, columnspan=2, sticky="e", pady=(4, 0))

        split = ttk.Panedwindow(self, orient="horizontal")
        split.grid(row=1, column=0, sticky="nsew", padx=10, pady=6)
        edit = ttk.Frame(split, padding=(2, 0, 6, 0))
        split.add(edit, weight=1)
        edit.columnconfigure(0, weight=1)
        edit.rowconfigure(1, weight=1)
        actions = ttk.Frame(edit)
        actions.grid(row=0, column=0, sticky="ew", pady=(2, 6))
        self.row_buttons = {}
        for key, action in (("new", self.add_row), ("delete", self.delete_row),
                            ("up", lambda: self.move_row(-1)), ("down", lambda: self.move_row(1))):
            button = ttk.Button(actions, text=self.t(key), width=7, command=action)
            button.pack(side="left", padx=(0, 3))
            self.row_buttons[key] = button
        ttk.Label(actions, textvariable=self.count, style="Hint.TLabel").pack(side="right")
        listing = ttk.Frame(edit)
        listing.grid(row=1, column=0, sticky="nsew")
        listing.rowconfigure(0, weight=1)
        listing.columnconfigure(0, weight=1)
        keys = ("level", "title_col", "printed", "actual")
        self.tree = ttk.Treeview(listing, columns=keys, show="headings", selectmode="browse", height=7)
        self.tree.grid(row=0, column=0, sticky="nsew")
        for key, col_width in zip(keys, (50, 196, 75, 84)):
            self.tree.heading(key, text=self.t(key))
            self.tree.column(key, width=col_width, minwidth=35, stretch=(key == "title_col"),
                             anchor="w" if key == "title_col" else "center")
        self.tree.tag_configure("invalid", foreground="#a03124")
        scroll = ttk.Scrollbar(listing, orient="vertical", command=self.tree.yview)
        scroll.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.bind("<<TreeviewSelect>>", self.load_selection)
        self.tree.bind("<Double-1>", lambda _event: self.title_entry.focus_set())
        self.tree.bind("<Delete>", lambda _event: self.delete_row())

        fields = ttk.Frame(edit, padding=(0, 8, 0, 2))
        fields.grid(row=2, column=0, sticky="ew")
        self.entries = {}
        for column, key in enumerate(("level", "printed", "fixed")):
            fields.columnconfigure(column, weight=1)
            ttk.Label(fields, text=self.t(key)).grid(row=0, column=column, sticky="w")
            entry = ttk.Entry(fields, textvariable=self.edit_vars[key], width=8)
            entry.grid(row=1, column=column, sticky="ew", padx=(0, 5))
            self.entries[key] = entry
        ttk.Label(fields, text=self.t("title_col")).grid(row=2, column=0, sticky="w", pady=(5, 0))
        self.title_entry = ttk.Entry(fields, textvariable=self.edit_vars["title"])
        self.title_entry.grid(row=3, column=0, columnspan=3, sticky="ew", padx=(0, 5))
        self.entries["title"] = self.title_entry
        ttk.Label(edit, textvariable=self.hint, wraplength=390, style="Hint.TLabel").grid(row=3, column=0, sticky="w", pady=(4, 0))

        self.pages = ttk.Notebook(split)
        split.add(self.pages, weight=2)
        self.source_pane = PagePane(self.pages, self, source=True)
        self.target_pane = PagePane(self.pages, self)
        self.pages.add(self.source_pane, text=self.t("source"))
        self.pages.add(self.target_pane, text=self.t("target"))
        self.source_pane.set_page(preview.toc_pages[0] if preview.toc_pages else 1)

        footer = ttk.Frame(self, padding=(12, 3, 12, 10))
        footer.grid(row=2, column=0, sticky="ew")
        footer.columnconfigure(0, weight=1)
        ttk.Label(footer, text=f"{self.t('save_as')}: {output_path}", wraplength=max(230, width - 395),
                  style="Hint.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Button(footer, text=self.t("cancel"), command=on_cancel).grid(row=0, column=1, padx=6)
        self.save_button = ttk.Button(footer, text=self.t("save"), style="Primary.TButton", command=self.submit)
        self.save_button.grid(row=0, column=2)

        for var in self.edit_vars.values():
            var.trace_add("write", self.edited)
        self.offset.trace_add("write", self.offset_changed)
        for row in preview.rows:
            self.insert_draft(RowDraft.from_row(row))
        items = self.tree.get_children()
        self.select(items[0] if items else None)
        self.grab_set()

    def t(self, key: str, **fields) -> str:
        return LABELS[key][self.language == "en"].format(**fields)

    def show_flagged_page(self) -> None:
        current = self.source_pane.page or 0
        page = next((number for number in self.flagged_pages if number > current), self.flagged_pages[0])
        self.pages.select(self.source_pane)
        self.source_pane.set_page(page)

    def document(self):
        if self.pdf is None:
            self.pdf = self.bookmarker.pymupdf.open(self.input_path)
        return self.pdf

    def close_document(self):
        if self.pdf is not None:
            self.pdf.close()
            self.pdf = None

    def hide_for_write(self) -> None:
        self.grab_release()
        self.withdraw()
        self.close_document()

    def restore_after_error(self) -> None:
        self.deiconify()
        self.grab_set()

    def destroy(self):
        self.close_document()
        super().destroy()

    def insert_draft(self, draft: RowDraft, index="end") -> str:
        iid = self.tree.insert("", index)
        self.drafts[iid] = draft
        self.refresh_item(iid)
        return iid

    def refresh_item(self, iid: str) -> None:
        draft = self.drafts[iid]
        page = draft.target(self.offset.get(), self.bookmarker.page_token_to_int)
        target = "" if page is None else str(page)
        if target and draft.fixed.strip():
            target += f" ({self.t('pin')})"
        valid = page is not None and 1 <= page <= self.preview.page_count
        self.tree.item(iid, values=(draft.level, draft.title, draft.printed, target), tags=() if valid else ("invalid",))

    def select(self, iid: str | None) -> None:
        if iid is not None:
            self.tree.selection_set(iid)
            self.tree.focus(iid)
            self.tree.see(iid)
        self.load_selection()

    def load_selection(self, _event=None) -> None:
        selected = self.tree.selection()
        self.current = selected[0] if selected else None
        self.loading = True
        draft = self.drafts.get(self.current)
        for key, var in self.edit_vars.items():
            var.set(getattr(draft, key) if draft else "")
            self.entries[key].state(["!disabled"] if draft else ["disabled"])
        self.loading = False
        self.refresh_target(draft)
        items = self.tree.get_children()
        self.count.set(self.t("count", n=len(items)))
        self.hint.set(self.t("hint" if items else "empty"))
        self.row_buttons["delete"].state(["!disabled"] if draft else ["disabled"])
        self.row_buttons["up"].state(["!disabled"] if draft and self.current != items[0] else ["disabled"])
        self.row_buttons["down"].state(["!disabled"] if draft and self.current != items[-1] else ["disabled"])
        self.save_button.state(["!disabled"] if items else ["disabled"])

    def edited(self, *_args) -> None:
        if self.loading or self.current is None:
            return
        draft = self.drafts[self.current]
        for key, var in self.edit_vars.items():
            setattr(draft, key, var.get())
        self.dirty = True
        self.refresh_item(self.current)
        self.refresh_target(draft)

    def refresh_target(self, draft: RowDraft | None) -> None:
        page = draft.target(self.offset.get(), self.bookmarker.page_token_to_int) if draft else None
        original = draft.original if draft else None
        point = original.origin_point if original is not None and original.origin_page == page else None
        self.target_pane.set_page(page, point)

    def offset_changed(self, *_args) -> None:
        self.dirty = True
        for iid in self.drafts:
            self.refresh_item(iid)
        if self.current:
            self.refresh_target(self.drafts[self.current])

    def add_row(self) -> None:
        index = self.tree.index(self.current) + 1 if self.current else "end"
        level = self.drafts[self.current].level if self.current else "1"
        self.select(self.insert_draft(RowDraft(level=level), index))
        self.dirty = True
        self.title_entry.focus_set()

    def delete_row(self) -> None:
        if self.current:
            iid = self.current
            neighbour = self.tree.next(iid) or self.tree.prev(iid)
            self.tree.delete(iid)
            del self.drafts[iid]
            self.select(neighbour or None)
            self.dirty = True

    def move_row(self, step: int) -> None:
        if self.current:
            target = self.tree.index(self.current) + step
            if 0 <= target < len(self.drafts):
                self.tree.move(self.current, "", target)
                self.select(self.current)
                self.dirty = True

    def reselect(self) -> None:
        if not self.dirty or messagebox.askyesno(self.title(), self.t("discard"), parent=self):
            self.on_reselect()

    def submit(self) -> None:
        try:
            offset = int(self.offset.get())
        except ValueError:
            self.offset_entry.focus_set()
            messagebox.showerror(self.title(), self.t("bad_offset"), parent=self)
            return
        try:
            rows = []
            for number, iid in enumerate(self.tree.get_children(), start=1):
                try:
                    rows.append(self.drafts[iid].to_row(self.bookmarker, number, self.t))
                except ValueError:
                    self.select(iid)
                    raise
            toc = self.bookmarker.reviewed_toc(rows, offset, self.preview.page_count, keep_positions=True)
        except ValueError as exc:
            messagebox.showerror(self.title(), str(exc), parent=self)
            return
        self.on_save(toc)
