#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
add_pdf_bookmarks_from_toc.py

功能：
    根据你手动指定的 PDF 目录页和页码偏移，读取目录条目并写入 PDF 书签。
    输出 PDF 可在 Adobe Acrobat / Adobe Reader 左侧“书签”面板中显示。

依赖：
    py -3 -m pip install pymupdf
    # 扫描版 PDF 需要 OCR：
    py -3 -m pip install rapidocr-onnxruntime

常用命令：
    # 1）手动指定目录页；不写 --page-offset 时默认取目录最后一页作为偏移量
    py -3 add_pdf_bookmarks_from_toc.py input.pdf --toc-pages 11-16

    # 2）手动指定目录页：第 2-4 页是目录页，输出到 out.pdf
    py -3 add_pdf_bookmarks_from_toc.py input.pdf -o out.pdf --toc-pages 2-4 --page-offset 7

    # 3）如果目录中“正文第 1 页”实际是 PDF 的第 8 页，则 offset = 7
    py -3 add_pdf_bookmarks_from_toc.py input.pdf -o out.pdf --toc-pages 2-4 --page-offset 7

    # 4）只预览解析结果，不写 PDF
    py -3 add_pdf_bookmarks_from_toc.py input.pdf --toc-pages 2-4 --page-offset 7 --dry-run

说明：
    PyMuPDF 的 doc.set_toc() 使用 1-based 页码，即 PDF 第 1 页写成 1。
    所以脚本里的 --page-offset 也是按照 1-based 页码计算：
        实际 PDF 页码 = 目录页码 + page_offset
    例如目录里写“绪论 ...... 1”，但它实际在 PDF 第 8 页，page_offset=7。
    不写 --page-offset 时，默认 page_offset = 目录最后一页的 PDF 页码。
    如需旧版自动猜目录页，可额外加 --auto，但不推荐批量处理时使用。
"""

from __future__ import annotations

import argparse
import io
import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

try:
    import pymupdf  # PyMuPDF >= 1.24 推荐名称
except ImportError:  # 兼容旧版
    try:
        import fitz as pymupdf
    except ImportError as exc:
        raise SystemExit("未安装 PyMuPDF。请先运行：pip install pymupdf") from exc


TocEntry = Tuple[int, str, int]  # level, title, page_in_pdf_1_based


@dataclass
class TextLayoutLine:
    page_index: int
    col: int
    x0: float
    y: float
    x1: float
    h: float
    text: str


@dataclass
class LayoutTocEntry:
    title: str
    printed_page: Optional[int]
    x0: float
    y: float
    col: int
    page_index: int


# 常见目录点线 / 省略号 / 空白
LEADER_CHARS = r"\.·•…⋯・_\-—–﹣－"

# 目录行末页码：阿拉伯数字或罗马数字。中文学位论文正文目录一般是阿拉伯数字。
PAGE_TOKEN_RE = r"(?P<page>\d{1,5}|[ivxlcdmIVXLCDM]{1,12})"

# 带点线的目录行： 1.1 研究背景 ........ 3
LINE_WITH_LEADER_RE = re.compile(
    rf"^(?P<title>.+?)\s*[{LEADER_CHARS}\s]{{2,}}\s*{PAGE_TOKEN_RE}\s*$"
)

# 无点线但最后一列是页码的目录行： 第1章 绪论 1 / 1.1 研究背景 3
LINE_SIMPLE_RE = re.compile(
    rf"^(?P<title>.+?)\s+{PAGE_TOKEN_RE}\s*$"
)

# 用于判断一行开头是否像目录条目，避免把普通页眉页脚误识别为书签
HEADING_PREFIX_RE = re.compile(
    r"^("
    r"第\s*[一二三四五六七八九十百千万零〇0-9]+\s*[章节篇部分]"
    r"|[0-9]+(?:\s*\.\s*[0-9]+)*\.?"
    r"|项目\s*\d+"
    r"|任务\s*\d+(?:\s*\.\s*\d+)*"
    r"|学习目标|项目概述|项目自测题|项目拓展"
    r"|任务陈述|知识准备|任务实施|任务总结"
    r"|[一二三四五六七八九十]+[、.．]"
    r"|绪论|上篇|中篇|下篇|第\s*[一二三四五六七八九十百千万零〇0-9]+\s*篇"
    r"|附录\s*[A-Za-z0-9一二三四五六七八九十零〇]*"
    r"|前言|下标符号说明|本章小结|习题|习题与思考题|主要符号表"
    r"|摘要|摘\s*要|ABSTRACT|Abstract|参考文献|References|Bibliography|致谢|Acknowledg(?:e)?ments?"
    r")"
)

# 有些中文 PDF 的目录文本抽取顺序是：
#   2. 2    30    抽水蓄能电站原理
# 而不是“标题 …… 30”。这里兼容这种“章节号 页码 标题”的格式。
LINE_NUMBER_PAGE_TITLE_RE = re.compile(
    rf"^(?P<num>\d+(?:\.\d+)+)\s+(?P<page>\d{{1,5}})\s+(?P<title>.+?)\s*(?:[{LEADER_CHARS}\s]+)?$"
)

# 兼容“1第1章 储能概述 ……” / “103第4章 电化学储能 ……”。
LINE_PAGE_PREFIX_CHAPTER_RE = re.compile(
    rf"^(?P<page>\d{{1,5}})\s*(?P<title>第\s*[一二三四五六七八九十百千万零〇0-9]+\s*[章节篇部分].+?)\s*(?:[{LEADER_CHARS}\s]+)?$"
)

# 兼容“97 习题 ……” / “100 参考文献 ……” / “101 主要符号表 ……”。
LINE_PAGE_PREFIX_TITLE_RE = re.compile(
    rf"^(?P<page>\d{{1,5}})\s+(?P<title>习题|习题与思考题|参考文献|主要符号表|本章小结|前言|推荐序[一二三四五六七八九十0-9]*)\s*(?:[{LEADER_CHARS}\s]+)?$"
)

SKIP_TITLE_RE = re.compile(
    r"^(目录|目\s*录|contents|table\s+of\s+contents|页码|page|chapter|section)$",
    re.IGNORECASE,
)

ROMAN_MAP = {
    "I": 1,
    "V": 5,
    "X": 10,
    "L": 50,
    "C": 100,
    "D": 500,
    "M": 1000,
}


def roman_to_int(s: str) -> Optional[int]:
    """把罗马数字转为整数；失败则返回 None。"""
    s = s.strip().upper()
    if not s or not re.fullmatch(r"[IVXLCDM]+", s):
        return None
    total = 0
    prev = 0
    for ch in reversed(s):
        val = ROMAN_MAP[ch]
        if val < prev:
            total -= val
        else:
            total += val
            prev = val
    return total if total > 0 else None


def normalize_line(line: str) -> str:
    """统一全角/半角、空白和不可见字符。"""
    line = unicodedata.normalize("NFKC", line)
    line = line.replace("\u200b", "").replace("\ufeff", "")
    line = line.replace("\t", " ").replace("　", " ")
    line = re.sub(r"\s+", " ", line).strip()
    return line


def normalize_title_numbering(text: str) -> str:
    """把 OCR 常见的“1. 2. 3”修正为“1.2.3”。"""
    text = normalize_line(text)
    text = re.sub(r"(?<=\d)\s*[,，]\s*(?=\d)", ".", text)
    text = re.sub(r"(?<=\d)\s*\.\s*(?=\d)", ".", text)
    text = re.sub(r"(?<=\d)\s*\.\s+(?=[\u4e00-\u9fffA-Za-z])", " ", text)
    return normalize_line(text)


def clean_title(title: str) -> str:
    title = normalize_title_numbering(title)
    title = re.sub(rf"\s*[{LEADER_CHARS}]+\s*$", "", title).strip()
    title = re.sub(r"\s+", " ", title)
    return title


def page_token_to_int(token: str) -> Optional[int]:
    token = token.strip()
    if token.isdigit():
        return int(token)
    return roman_to_int(token)


def infer_level(title: str) -> int:
    """
    根据标题编号推断书签层级：
      第1章 / 1 / 参考文献 -> 1级
      1.1 -> 2级
      1.1.1 -> 3级
    """
    t = normalize_title_numbering(title)

    if re.match(r"^项目\s*\d+", t):
        return 1
    if re.match(r"^(学习目标|项目概述|项目自测题|项目拓展)", t):
        return 2
    if re.match(r"^任务\s*\d+(?:\.\d+)*", t):
        return 2
    if is_part_heading(t) or re.match(r"^绪论$", t):
        return 1
    if re.match(r"^(任务陈述|知识准备|任务实施|任务总结|[一二三四五六七八九十]+[、.．])", t):
        return 3

    # 1.2.3 标题 / 1.2.3. 标题
    m = re.match(r"^([0-9]+(?:\.[0-9]+)+)\.?\s+", t)
    if m:
        return min(m.group(1).count(".") + 1, 6)

    # 1 绪论 / 1. 绪论
    if re.match(r"^[0-9]+\.?\s+", t):
        return 1

    # 第1章 / 第一章 / 第一节
    m = re.match(r"^第\s*[一二三四五六七八九十百千万零〇0-9]+\s*([章节篇部分])", t)
    if m:
        return 2 if m.group(1) == "节" else 1

    if re.match(r"^(本章小结|思考题与习题|习题|习题与思考题|参考文献|主要符号表)", t):
        return 2
    if re.match(r"^附录\s+[A-Za-z0-9一二三四五六七八九十零〇]", t):
        return 2
    if re.match(r"^(前言|下标符号说明|附录|摘要|摘 要|ABSTRACT|Abstract|References|Bibliography|致谢|Acknowledg)", t):
        return 1

    return 1


def has_heading_prefix(title: str) -> bool:
    return bool(HEADING_PREFIX_RE.match(clean_title(title)))


def is_part_heading(title: str) -> bool:
    t = clean_title(title)
    return bool(
        re.match(r"^(上|中|下|前|后)\s*[篇编部卷]", t)
        or re.match(r"^第\s*[一二三四五六七八九十百千万零〇0-9]+\s*[篇编部卷]", t)
        or re.match(r"^part\s+[ivxlcdm0-9]+", t, re.IGNORECASE)
    )


def is_prologue_heading(title: str) -> bool:
    return bool(re.fullmatch(r"绪\s*论|概\s*论|导\s*论", clean_title(title)))


def is_chapter_heading(title: str) -> bool:
    t = clean_title(title)
    return bool(
        re.match(r"^第\s*[一二三四五六七八九十百千万零〇0-9]+\s*章", t)
        or re.match(r"^chapter\s+\d+", t, re.IGNORECASE)
    )


def parse_toc_heading_without_page(line: str) -> Optional[Tuple[int, str]]:
    """识别目录中无独立页码的结构标题，如“上篇 / 下篇 / 绪论”。"""
    title = clean_title(line)
    if not title or should_skip_line(title) or is_directory_title(title):
        return None
    if parse_toc_line_title_page(title, allow_plain_unprefixed=True):
        return None
    if is_part_heading(title) or is_prologue_heading(title):
        return 1, title
    if is_chapter_heading(title):
        return infer_level(title), title
    return None


def contextualize_unnumbered_levels(entries: List[TocEntry]) -> List[TocEntry]:
    """
    双栏教材目录里常有“任务实施”下面的实操标题，或“项目拓展”下面的案例标题。
    这些标题通常没有“任务/一、二、三”前缀，但仍应挂在当前项目/任务下，不能变成一级书签。
    """
    fixed: List[TocEntry] = []
    structured_seen = False

    for level, title, page in entries:
        title_clean = clean_title(title)
        prefixed = has_heading_prefix(title_clean)
        if prefixed:
            structured_seen = True
        elif structured_seen and fixed:
            prev_level, prev_title, _prev_page = fixed[-1]
            prev_title_clean = clean_title(prev_title)
            if re.match(r"^(任务实施|项目拓展)", prev_title_clean):
                level = min(prev_level + 1, 6)
            elif prev_level >= 2:
                level = prev_level
            else:
                level = 2
        fixed.append((level, title, page))

    return fixed


def looks_like_toc_title(title: str, require_heading_prefix: bool = False) -> bool:
    t = clean_title(title)
    if not t or len(t) < 2:
        return False
    if SKIP_TITLE_RE.match(t):
        return False
    if re.fullmatch(r"[0-9ivxlcdmIVXLCDM\.\s]+", t):
        return False
    if require_heading_prefix and not HEADING_PREFIX_RE.match(t):
        return False
    return True


def should_skip_line(line: str) -> bool:
    t = normalize_line(line)
    if t in {"目录", "目 录"}:
        return True
    if re.search(r"电力系统.*继电保护.*第\s*\d+\s*版", t):
        return True
    if re.fullmatch(r".*第\s*\d+\s*版.*微课版.*", t):
        return True
    return False


def split_packed_toc_line(raw: str) -> List[str]:
    """
    兼容文本抽取把双栏目录压成一行的情况：
        左栏标题 ...... 1     右栏标题 ...... 15
    先按“页码 + 大空白 + 下一项”切开，再交给单条目录解析。
    """
    raw = raw.rstrip()
    if not raw.strip():
        return [raw]

    pattern = re.compile(r"\S.*?\d{1,5}(?=\s{2,}\S|$)")
    parts = [m.group(0).strip() for m in pattern.finditer(raw)]
    if len(parts) >= 2:
        return parts
    return [raw]


def parse_toc_line_title_page(
    line: str,
    *,
    require_heading_prefix: bool = False,
    allow_plain_unprefixed: bool = False,
) -> Optional[Tuple[str, int]]:
    """解析单行目录，返回 (title, printed_page)。层级可由文字规则或版面缩进另行推断。"""
    line = normalize_title_numbering(line)
    if not line:
        return None

    m = LINE_NUMBER_PAGE_TITLE_RE.match(line)
    if m:
        printed_page = int(m.group("page"))
        title = clean_title(f"{m.group('num')} {m.group('title')}")
        if looks_like_toc_title(title, require_heading_prefix=require_heading_prefix):
            return title, printed_page

    m = LINE_PAGE_PREFIX_CHAPTER_RE.match(line)
    if m:
        printed_page = int(m.group("page"))
        title = clean_title(m.group("title"))
        if looks_like_toc_title(title, require_heading_prefix=require_heading_prefix):
            return title, printed_page

    m = LINE_PAGE_PREFIX_TITLE_RE.match(line)
    if m:
        printed_page = int(m.group("page"))
        title = clean_title(m.group("title"))
        if looks_like_toc_title(title, require_heading_prefix=require_heading_prefix):
            return title, printed_page

    m = LINE_WITH_LEADER_RE.match(line)
    if not m:
        m = LINE_SIMPLE_RE.match(line)
    if not m:
        return None

    title = clean_title(m.group("title"))
    printed_page = page_token_to_int(m.group("page"))
    if printed_page is None:
        return None
    title = re.sub(rf"[\s:：.\-·•…⋯]*{printed_page}\s*$", "", title).strip()
    title = clean_title(title)

    # 没有点线的情况下更容易误判，要求行首更像章节标题
    no_leader = not LINE_WITH_LEADER_RE.match(line)
    if no_leader and not allow_plain_unprefixed and not HEADING_PREFIX_RE.match(title):
        return None

    if not looks_like_toc_title(title, require_heading_prefix=require_heading_prefix):
        return None

    return title, printed_page


def parse_toc_line(line: str, *, require_heading_prefix: bool = False) -> Optional[Tuple[int, str, int]]:
    """解析单行目录，返回 (level, title, printed_page)。"""
    parsed = parse_toc_line_title_page(line, require_heading_prefix=require_heading_prefix)
    if not parsed:
        return None
    title, printed_page = parsed
    return infer_level(title), title, printed_page


def parse_page_range(spec: str, page_count: int) -> List[int]:
    """
    把 1-based 页码范围转为 0-based 列表。
    支持："2-4,7,9-10"。
    """
    result = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a), int(b)
            if start > end:
                start, end = end, start
            result.extend(range(start - 1, end))
        else:
            result.append(int(part) - 1)

    # 去重并过滤越界
    result = sorted(set(p for p in result if 0 <= p < page_count))
    if not result:
        raise ValueError("目录页范围为空或越界。")
    return result


def detect_two_column_split_x(words: Sequence[Tuple[Any, ...]], page_width: float) -> float:
    """目录固定为左右两栏时，用靠近页面中线的字块空隙确定分栏线。"""
    centers = sorted((float(w[0]) + float(w[2])) / 2 for w in words if str(w[4]).strip())
    if len(centers) < 8:
        return page_width / 2

    middle_min = page_width * 0.42
    middle_max = page_width * 0.58
    gaps = [
        (centers[i + 1] - centers[i], centers[i], centers[i + 1])
        for i in range(len(centers) - 1)
        if middle_min <= (centers[i] + centers[i + 1]) / 2 <= middle_max
    ]
    if not gaps:
        return page_width / 2

    gap, left, right = max(gaps, key=lambda item: item[0])
    if gap < page_width * 0.035:
        return page_width / 2
    return (left + right) / 2


def extract_layout_lines_from_page(
    page: "pymupdf.Page",
    page_index: int,
    *,
    toc_layout: str,
) -> List[TextLayoutLine]:
    """
    按“左右栏 + 物理行”抽取目录。
    这里不再依赖 PyMuPDF 的整页文本顺序，因为双栏目录经常会被抽成左右交错的一行。
    """
    raw_words = page.get_text("words", sort=True)
    if not raw_words:
        return []

    page_width = float(page.rect.width)
    split_x = detect_two_column_split_x(raw_words, page_width) if toc_layout == "double" else page_width + 1
    word_items: List[Tuple[int, float, float, float, float, str]] = []
    heights: List[float] = []

    for word in raw_words:
        x0, y0, x1, y1, text = word[:5]
        text = normalize_line(str(text))
        if not text:
            continue
        x0_f = float(x0)
        y0_f = float(y0)
        x1_f = float(x1)
        y1_f = float(y1)
        h = y1_f - y0_f
        if h <= 1:
            continue
        col = 0 if toc_layout == "single" or (x0_f + x1_f) / 2 < split_x else 1
        word_items.append((col, x0_f, y0_f, x1_f, y1_f, text))
        heights.append(h)

    if not word_items:
        return []

    median_h = median(heights) if heights else 10.0
    line_tol = max(3.0, median_h * 0.65)
    lines: List[TextLayoutLine] = []

    for col in (0, 1):
        col_words = [w for w in word_items if w[0] == col]
        col_words.sort(key=lambda w: ((w[2] + w[4]) / 2, w[1]))
        groups: List[List[Tuple[int, float, float, float, float, str]]] = []
        group_y: List[float] = []

        for word in col_words:
            yc = (word[2] + word[4]) / 2
            if groups and abs(yc - group_y[-1]) <= line_tol:
                groups[-1].append(word)
                group_y[-1] = sum((w[2] + w[4]) / 2 for w in groups[-1]) / len(groups[-1])
            else:
                groups.append([word])
                group_y.append(yc)

        for group in groups:
            group.sort(key=lambda w: w[1])
            text = normalize_line(" ".join(w[5] for w in group))
            if not text:
                continue
            x0 = min(w[1] for w in group)
            y0 = min(w[2] for w in group)
            x1 = max(w[3] for w in group)
            y1 = max(w[4] for w in group)
            lines.append(
                TextLayoutLine(
                    page_index=page_index,
                    col=col,
                    x0=x0,
                    y=(y0 + y1) / 2,
                    x1=x1,
                    h=y1 - y0,
                    text=text,
                )
            )

    return lines


def extract_layout_lines_from_pages(
    doc: "pymupdf.Document",
    pages_0_based: Sequence[int],
    *,
    toc_layout: str,
) -> List[TextLayoutLine]:
    lines: List[TextLayoutLine] = []
    for pno in pages_0_based:
        lines.extend(extract_layout_lines_from_page(doc[pno], pno, toc_layout=toc_layout))
    return lines


def clean_layout_fragment(text: str) -> str:
    text = normalize_title_numbering(text)
    text = re.sub(rf"\s*[{LEADER_CHARS}]+\s*$", "", text).strip()
    return clean_title(text)


def is_possible_layout_fragment(text: str) -> bool:
    t = clean_layout_fragment(text)
    if not t or len(t) < 2:
        return False
    if should_skip_line(t) or SKIP_TITLE_RE.match(t):
        return False
    if re.fullmatch(PAGE_TOKEN_RE, t):
        return False
    return bool(re.search(r"[\u4e00-\u9fffA-Za-z]", t))


def should_merge_pending_layout(
    pending: Sequence[TextLayoutLine],
    current: TextLayoutLine,
    current_title: str,
) -> bool:
    if not pending:
        return False
    if has_heading_prefix(current_title):
        return False
    last = pending[-1]
    vertical_gap = current.y - last.y
    max_gap = max(current.h, last.h, 8.0) * 2.4
    if vertical_gap < 0 or vertical_gap > max_gap:
        return False
    return abs(current.x0 - last.x0) <= 35 or current.x0 >= last.x0


def cluster_indent_values(values: Sequence[float], tolerance: float = 8.0) -> List[float]:
    centers: List[float] = []
    counts: List[int] = []
    for value in sorted(values):
        if not centers or abs(value - centers[-1]) > tolerance:
            centers.append(value)
            counts.append(1)
        else:
            count = counts[-1] + 1
            centers[-1] = (centers[-1] * counts[-1] + value) / count
            counts[-1] = count
    return centers


def level_from_indent(indent: float, centers: Sequence[float]) -> int:
    if not centers:
        return 1
    idx = min(range(len(centers)), key=lambda i: abs(indent - centers[i]))
    return min(idx + 1, 6)


def snapped_indent(indent: float, centers: Sequence[float]) -> float:
    if not centers:
        return indent
    return centers[min(range(len(centers)), key=lambda i: abs(indent - centers[i]))]


def levels_from_indent_sequence(
    entries: Sequence[LayoutTocEntry],
    indents: Sequence[float],
    centers: Sequence[float],
    *,
    tolerance: float = 8.0,
) -> List[int]:
    """
    用“缩进栈”推断层级。
    全局缩进只负责把细微坐标误差聚类；真正的父子关系由阅读顺序中的缩进升降决定。
    """
    levels: List[int] = []
    stack: List[Tuple[float, int]] = []

    for entry, raw_indent in zip(entries, indents):
        indent = snapped_indent(raw_indent, centers)
        title = clean_title(entry.title)
        force_top = bool(
            re.match(r"^项目\s*\d+", title)
            or re.match(r"^第\s*[一二三四五六七八九十百千万零〇0-9]+\s*章", title)
            or re.match(r"^chapter\s+\d+", title, re.IGNORECASE)
            or re.match(r"^appendix\b", title, re.IGNORECASE)
        )

        if force_top and (not centers or indent <= centers[0] + tolerance):
            level = 1
            stack = [(indent, level)]
            levels.append(level)
            continue

        if not stack:
            level = 1
            stack = [(indent, level)]
            levels.append(level)
            continue

        match_idx = None
        for idx in range(len(stack) - 1, -1, -1):
            if abs(indent - stack[idx][0]) <= tolerance:
                match_idx = idx
                break

        if match_idx is not None:
            level = stack[match_idx][1]
            stack = stack[: match_idx + 1]
        elif indent > stack[-1][0] + tolerance:
            level = min(stack[-1][1] + 1, 6)
            stack.append((indent, level))
        else:
            lower_idx = None
            for idx in range(len(stack) - 1, -1, -1):
                if stack[idx][0] < indent - tolerance:
                    lower_idx = idx
                    break
            if lower_idx is None:
                level = 1
                stack = [(indent, level)]
            else:
                level = min(stack[lower_idx][1] + 1, 6)
                stack = stack[: lower_idx + 1]
                stack.append((indent, level))

        levels.append(level)

    return levels


def parse_entries_from_layout_lines(lines: Sequence[TextLayoutLine]) -> List[Tuple[int, str, int]]:
    """
    根据双栏目录的版面规律解析目录：
      1. 每页固定先读左栏，再读右栏；
      2. 同一条目的换行会按物理相邻行拼回标题；
      3. 书签层级由相对缩进聚类得到，而不是只看标题文字。
    """
    if not lines:
        return []

    grouped: Dict[Tuple[int, int], List[TextLayoutLine]] = {}
    for line in lines:
        grouped.setdefault((line.page_index, line.col), []).append(line)

    layout_entries: List[LayoutTocEntry] = []
    for page_index in sorted({line.page_index for line in lines}):
        for col in (0, 1):
            pending: List[TextLayoutLine] = []
            col_lines = sorted(grouped.get((page_index, col), []), key=lambda line: (line.y, line.x0))
            for line in col_lines:
                text = normalize_line(line.text)
                if not text or should_skip_line(text):
                    pending = []
                    continue

                heading = parse_toc_heading_without_page(text)
                if heading:
                    _heading_level, title = heading
                    layout_entries.append(
                        LayoutTocEntry(
                            title=title,
                            printed_page=None,
                            x0=line.x0,
                            y=line.y,
                            col=col,
                            page_index=page_index,
                        )
                    )
                    pending = []
                    continue

                parsed = parse_toc_line_title_page(text, allow_plain_unprefixed=True)
                if parsed:
                    title, printed_page = parsed
                    x0 = line.x0
                    y = line.y

                    if should_merge_pending_layout(pending, line, title):
                        prefix = clean_title(" ".join(clean_layout_fragment(item.text) for item in pending))
                        if prefix:
                            title = clean_title(prefix + " " + title)
                            x0 = min([item.x0 for item in pending] + [line.x0])
                            y = pending[0].y
                    pending = []

                    if looks_like_toc_title(title):
                        layout_entries.append(
                            LayoutTocEntry(
                                title=title,
                                printed_page=printed_page,
                                x0=x0,
                                y=y,
                                col=col,
                                page_index=page_index,
                            )
                        )
                    continue

                if is_possible_layout_fragment(text):
                    if pending and line.y - pending[-1].y > max(line.h, pending[-1].h, 8.0) * 2.4:
                        pending = []
                    pending.append(line)
                else:
                    pending = []

    if not layout_entries:
        return []

    for idx, entry in enumerate(layout_entries):
        if entry.printed_page is not None:
            continue
        next_page = next(
            (
                later.printed_page
                for later in layout_entries[idx + 1 :]
                if later.printed_page is not None
            ),
            None,
        )
        if next_page is not None:
            entry.printed_page = next_page

    col_origins: Dict[int, float] = {}
    for col in (0, 1):
        xs = [entry.x0 for entry in layout_entries if entry.col == col]
        if xs:
            col_origins[col] = min(xs)

    indents = [
        max(0.0, entry.x0 - col_origins.get(entry.col, entry.x0))
        for entry in layout_entries
    ]
    indent_centers = cluster_indent_values(indents)
    levels = levels_from_indent_sequence(layout_entries, indents, indent_centers)

    parsed_entries: List[Tuple[int, str, int]] = []
    for entry, level in zip(layout_entries, levels):
        if entry.printed_page is None:
            continue
        parsed_entries.append((level, entry.title, entry.printed_page))

    return parsed_entries


def extract_text_lines_from_page(page: "pymupdf.Page") -> List[str]:
    blocks = page.get_text("blocks", sort=True)
    usable_blocks = []
    page_width = float(page.rect.width)

    for block in blocks:
        x0, y0, x1, y1, text = block[:5]
        text = str(text)
        if not text.strip():
            continue
        # 过滤扫描边缘/装饰线等极窄文本块。
        if (x1 - x0) < page_width * 0.08:
            continue
        usable_blocks.append((float(x0), float(y0), float(x1), float(y1), text))

    xs = sorted((x0 + x1) / 2 for x0, _y0, x1, _y1, _text in usable_blocks)
    split_x: Optional[float] = None
    if len(xs) >= 8:
        gaps = [
            (xs[i + 1] - xs[i], xs[i], xs[i + 1])
            for i in range(len(xs) - 1)
            if page_width * 0.18 < (xs[i] + xs[i + 1]) / 2 < page_width * 0.82
        ]
        if gaps:
            gap, left, right = max(gaps, key=lambda item: item[0])
            if gap > page_width * 0.18:
                split_x = (left + right) / 2

    if split_x is None:
        return page.get_text("text", sort=True).splitlines()

    left_blocks = [b for b in usable_blocks if (b[0] + b[2]) / 2 < split_x]
    right_blocks = [b for b in usable_blocks if (b[0] + b[2]) / 2 >= split_x]
    if len(left_blocks) < 3 or len(right_blocks) < 3:
        return page.get_text("text", sort=True).splitlines()

    ordered = sorted(left_blocks, key=lambda b: (b[1], b[0])) + sorted(right_blocks, key=lambda b: (b[1], b[0]))
    lines: List[str] = []
    for _x0, _y0, _x1, _y1, text in ordered:
        lines.extend(text.splitlines())
    return lines


def extract_lines_from_pages(doc: "pymupdf.Document", pages_0_based: Sequence[int]) -> List[str]:
    lines: List[str] = []
    for pno in pages_0_based:
        page = doc[pno]
        lines.extend(extract_text_lines_from_page(page))
    return lines


@dataclass
class OcrWord:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    xc: float
    yc: float
    h: float
    score: float


@dataclass
class OcrLine:
    col: int
    y: float
    h: float
    text: str
    page_num: Optional[int] = None
    page_score: float = 0.0


def load_ocr_engine() -> Any:
    try:
        from rapidocr_onnxruntime import RapidOCR
    except ImportError as exc:
        raise RuntimeError(
            "这是扫描版 PDF，自动读目录需要 OCR。请先运行："
            "python -m pip install rapidocr-onnxruntime"
        ) from exc
    return RapidOCR()


def render_page_for_ocr(doc: "pymupdf.Document", page_0_based: int, scale: float) -> Any:
    try:
        from PIL import Image
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("OCR 需要 Pillow 和 numpy。请运行：python -m pip install rapidocr-onnxruntime") from exc

    pix = doc[page_0_based].get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
    img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
    return img, np.array(img)


def ocr_words_for_page(
    doc: "pymupdf.Document",
    page_0_based: int,
    ocr_engine: Any,
    *,
    scale: float,
    min_score: float,
) -> Tuple[Any, List[OcrWord]]:
    img, arr = render_page_for_ocr(doc, page_0_based, scale)
    result, _elapsed = ocr_engine(arr)
    words: List[OcrWord] = []

    for item in result or []:
        if len(item) < 3:
            continue
        box, text, score = item
        try:
            score_f = float(score)
        except Exception:
            score_f = 0.0
        if score_f < min_score:
            continue

        text = normalize_line(str(text))
        if not text:
            continue
        xs = [float(p[0]) for p in box]
        ys = [float(p[1]) for p in box]
        x0, x1 = min(xs), max(xs)
        y0, y1 = min(ys), max(ys)
        words.append(
            OcrWord(
                text=text,
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                xc=(x0 + x1) / 2,
                yc=(y0 + y1) / 2,
                h=max(1.0, y1 - y0),
                score=score_f,
            )
        )

    return img, words


def looks_like_page_number_word(text: str) -> bool:
    t = normalize_line(text)
    if not t:
        return False
    if re.search(r"[\u4e00-\u9fffA-Za-z]", t):
        return False
    # "2.3.1" 是章节编号，不是页码；".161" / "161" 才像 OCR 页码碎片。
    if re.search(r"\d\s*[.．]\s*\d", t):
        return False
    stripped = re.sub(r"^\D+|\D+$", "", t)
    return bool(re.fullmatch(r"\d{1,4}", stripped))


def guess_ocr_split(words: Sequence[OcrWord], width: int) -> float:
    """估算分栏线；忽略页码碎片，只用标题文字的横向空隙判断。"""
    centers = sorted(
        w.xc
        for w in words
        if 0.06 * width < w.xc < 0.94 * width and not looks_like_page_number_word(w.text)
    )
    if len(centers) < 8:
        return width * 0.52

    gaps = [
        (centers[i + 1] - centers[i], centers[i], centers[i + 1])
        for i in range(len(centers) - 1)
    ]
    gaps = [g for g in gaps if width * 0.30 < (g[1] + g[2]) / 2 < width * 0.70]
    if not gaps:
        return width * 0.52

    gap, left, right = max(gaps, key=lambda g: g[0])
    if gap < width * 0.045:
        return width * 0.52
    return (left + right) / 2


def group_ocr_words_to_lines(
    words: Sequence[OcrWord],
    width: int,
    height: int,
    *,
    toc_layout: str,
) -> Tuple[List[OcrLine], float, float]:
    body_words = [
        w
        for w in words
        if 0.055 * height < w.yc < 0.94 * height
        and not (w.yc > 0.88 * height and re.fullmatch(r"[0-9IVXLCDMivxlcdm]+", w.text))
    ]
    if not body_words:
        return [], width * 0.52, 24.0

    split_x = guess_ocr_split(body_words, width) if toc_layout == "double" else width + 1
    heights = sorted(w.h for w in body_words)
    med_h = median(heights)
    y_threshold = max(10.0, min(36.0, med_h * 0.72))
    title_words = [
        w
        for w in body_words
        if not (
            looks_like_page_number_word(w.text)
            and (w.xc > split_x - width * 0.18 or w.xc > width * 0.75)
        )
    ]

    lines: List[OcrLine] = []
    columns = (0, 1) if toc_layout == "double" else (0,)
    for col in columns:
        if col == 0:
            col_words = [w for w in title_words if w.xc < split_x]
        else:
            col_words = [w for w in title_words if w.xc >= split_x]
        col_words.sort(key=lambda w: (w.yc, w.x0))

        groups: List[List[OcrWord]] = []
        group_ys: List[float] = []
        for word in col_words:
            target = None
            for idx in range(max(0, len(groups) - 3), len(groups)):
                if abs(word.yc - group_ys[idx]) <= y_threshold:
                    target = idx
                    break
            if target is None:
                groups.append([word])
                group_ys.append(word.yc)
            else:
                groups[target].append(word)
                group_ys[target] = sum(w.yc for w in groups[target]) / len(groups[target])

        for group, group_y in zip(groups, group_ys):
            group = sorted(group, key=lambda w: w.x0)
            text = normalize_title_numbering(" ".join(w.text for w in group))
            if not text:
                continue
            line_h = max(w.h for w in group)
            lines.append(OcrLine(col=col, y=group_y, h=line_h, text=text))

    # 阅读顺序：单栏从上到下；双栏先左栏再右栏。
    lines.sort(key=lambda line: (line.col, line.y))
    return lines, split_x, float(med_h)


def ocr_page_number_centers(
    words: Sequence[OcrWord],
    width: int,
    split_x: float,
    *,
    toc_layout: str,
) -> Dict[int, float]:
    centers: Dict[int, float] = {}
    if toc_layout == "single":
        candidates = [
            w.xc
            for w in words
            if width * 0.72 <= w.xc <= width * 0.98
            and looks_like_page_number_word(w.text)
            and not (len(re.sub(r"\D", "", w.text)) == 1 and w.score < 0.45)
        ]
        centers[0] = float(median(candidates)) if candidates else width * 0.90
        return centers

    fallback = {0: width * 0.49, 1: width * 0.925}
    ranges = {
        0: (max(0.0, split_x - width * 0.22), min(width, split_x + width * 0.10)),
        1: (max(0.0, width * 0.82), min(width, width * 0.98)),
    }

    for col, (left, right) in ranges.items():
        candidates = [
            w.xc
            for w in words
            if left <= w.xc <= right
            and looks_like_page_number_word(w.text)
            and not (len(re.sub(r"\D", "", w.text)) == 1 and w.score < 0.45)
        ]
        centers[col] = float(median(candidates)) if candidates else fallback[col]

    return centers


def clean_ocr_page_number(text: str) -> Optional[int]:
    digits = re.sub(r"\D", "", normalize_line(text))
    if not digits or len(digits) > 4:
        return None
    try:
        value = int(digits)
    except ValueError:
        return None
    return value if value > 0 else None


def recognize_page_numbers_for_lines(
    img: Any,
    lines: Sequence[OcrLine],
    centers: Dict[int, float],
    ocr_engine: Any,
    *,
    median_height: float,
) -> None:
    try:
        from PIL import ImageEnhance, ImageOps
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("OCR 需要 Pillow 和 numpy。请运行：python -m pip install rapidocr-onnxruntime") from exc

    crops = []
    crop_jobs: List[Tuple[int, int]] = []
    crop_specs = [
        (max(70, int(img.width * 0.045)), max(42, int(median_height * 1.45))),
        (max(92, int(img.width * 0.056)), max(46, int(median_height * 1.65))),
        (max(70, int(img.width * 0.045)), max(58, int(median_height * 2.35))),
        (max(130, int(img.width * 0.095)), max(58, int(median_height * 2.35))),
    ]

    for line_index, line in enumerate(lines):
        # 页码区域在每一栏最右侧；标题太靠页脚的罗马页码不参与。
        if line.y > img.height * 0.91:
            continue
        center = centers.get(line.col, img.width * (0.49 if line.col == 0 else 0.925))
        for spec_index, (win_w, win_h) in enumerate(crop_specs):
            x0 = int(max(0, center - win_w / 2))
            x1 = int(min(img.width, center + win_w / 2))
            y0 = int(max(0, line.y - win_h / 2))
            y1 = int(min(img.height, line.y + win_h / 2))
            if x1 <= x0 or y1 <= y0:
                continue

            crop = img.crop((x0, y0, x1, y1))
            crop = ImageOps.grayscale(crop)
            crop = ImageEnhance.Contrast(crop).enhance(2.8)
            crop = crop.resize((crop.width * 4, crop.height * 4))
            crops.append(np.array(crop.convert("RGB")))
            crop_jobs.append((line_index, spec_index))

    if not crops:
        return

    results, _elapsed = ocr_engine.text_recognizer(crops)
    candidates: Dict[int, List[Tuple[int, float, int]]] = {}
    for (line_index, spec_index), rec in zip(crop_jobs, results):
        if len(rec) < 2:
            continue
        text, score = rec
        page_num = clean_ocr_page_number(str(text))
        if page_num is None:
            continue
        try:
            score_f = float(score)
        except Exception:
            score_f = 0.0
        if score_f < 0.08:
            continue
        candidates.setdefault(line_index, []).append((page_num, score_f, spec_index))

    for line_index, nums in candidates.items():
        # 更宽的裁剪更容易读全两位/三位页码；窄裁剪对单个数字更稳。
        nums.sort(key=lambda item: (item[1] + min(len(str(item[0])), 3) * 0.06 + item[2] * 0.01), reverse=True)
        page_num, score_f, _width_index = nums[0]
        lines[line_index].page_num = page_num
        lines[line_index].page_score = score_f


def replace_or_append_page_number(line_text: str, page_num: Optional[int], page_score: float) -> str:
    line_text = normalize_title_numbering(line_text)
    if page_num is None:
        return line_text

    # 如果整行已经有 OCR 识别出的页码，页码区二次识别通常更准；置信度过低时保留原结果。
    has_tail_page = re.search(r"\s+(\d{1,5})\s*$", line_text)
    if has_tail_page and page_score < 0.28:
        return line_text
    if has_tail_page:
        old_page = int(has_tail_page.group(1))
        if old_page == page_num:
            return line_text
        if old_page >= 10 and page_num < 10 and page_score < 0.45:
            return line_text
        if len(str(page_num)) < len(str(old_page)) and page_score < 0.50:
            return line_text
        return re.sub(r"\s+\d{1,5}\s*$", f" {page_num}", line_text)

    candidate_title = clean_title(line_text)
    if page_score < 0.18:
        return line_text
    if HEADING_PREFIX_RE.match(candidate_title) or len(candidate_title) <= 16:
        return f"{line_text} {page_num}"
    return line_text


def extract_lines_from_pages_ocr(
    doc: "pymupdf.Document",
    pages_0_based: Sequence[int],
    ocr_engine: Any,
    *,
    toc_layout: str,
    scale: float = 3.0,
    min_score: float = 0.30,
) -> List[str]:
    lines: List[str] = []
    for pno in pages_0_based:
        img, words = ocr_words_for_page(doc, pno, ocr_engine, scale=scale, min_score=min_score)
        page_lines, split_x, med_h = group_ocr_words_to_lines(words, img.width, img.height, toc_layout=toc_layout)
        centers = ocr_page_number_centers(words, img.width, split_x, toc_layout=toc_layout)
        recognize_page_numbers_for_lines(img, page_lines, centers, ocr_engine, median_height=med_h)
        lines.extend(replace_or_append_page_number(line.text, line.page_num, line.page_score) for line in page_lines)
    return lines


def parse_entries_from_lines(lines: Iterable[str], *, require_heading_prefix: bool = False) -> List[Tuple[int, str, int]]:
    """
    解析目录行。
    对 PDF 提取时“标题”和“页码”被拆成两行的情况，会尝试合并相邻行。
    """
    entries: List[Tuple[int, str, int]] = []
    buffer = ""
    pending_headings: List[Tuple[int, str]] = []

    def append_parsed(parsed: Tuple[int, str, int]) -> None:
        nonlocal pending_headings
        for heading_level, heading_title in pending_headings:
            entries.append((heading_level, heading_title, parsed[2]))
        pending_headings = []
        entries.append(parsed)

    logical_lines: List[str] = []
    for raw in lines:
        logical_lines.extend(split_packed_toc_line(raw))

    for raw in logical_lines:
        line = normalize_line(raw)
        if not line or should_skip_line(line):
            continue

        heading = parse_toc_heading_without_page(line)
        if heading:
            pending_headings.append(heading)
            buffer = ""
            continue

        if buffer:
            if HEADING_PREFIX_RE.match(line) and HEADING_PREFIX_RE.match(buffer):
                parsed = parse_toc_line(line, require_heading_prefix=require_heading_prefix)
                if parsed:
                    append_parsed(parsed)
                    buffer = ""
                    continue
                buffer = line
                continue
            if HEADING_PREFIX_RE.match(line) and not HEADING_PREFIX_RE.match(buffer):
                parsed = parse_toc_line(line, require_heading_prefix=require_heading_prefix)
                if parsed:
                    append_parsed(parsed)
                    buffer = ""
                    continue
                buffer = line
                continue

            combined = normalize_line(buffer + " " + line)
            parsed = parse_toc_line(combined, require_heading_prefix=require_heading_prefix)
            if parsed:
                append_parsed(parsed)
                buffer = ""
                continue

            parsed = parse_toc_line(line, require_heading_prefix=require_heading_prefix)
            if parsed:
                append_parsed(parsed)
                buffer = ""
                continue

            # 防止 buffer 无限变长；保留最近的可疑标题行
            if len(combined) <= 180:
                buffer = combined
            else:
                buffer = line if not re.fullmatch(PAGE_TOKEN_RE, line) else ""
        else:
            parsed = parse_toc_line(line, require_heading_prefix=require_heading_prefix)
            if parsed:
                append_parsed(parsed)
                buffer = ""
                continue

            # 只把不像纯页码的行作为候选标题片段
            if not re.fullmatch(PAGE_TOKEN_RE, line):
                buffer = line

    return entries


def normalize_levels(entries: List[TocEntry]) -> List[TocEntry]:
    """
    PyMuPDF 要求相邻书签层级不能跳级太多。
    例如不能从 1 级直接跳到 3 级；这里自动压平为 2 级。
    """
    if not entries:
        return entries

    fixed: List[TocEntry] = []
    prev_level = 0
    for level, title, page in entries:
        level = max(1, int(level))
        if prev_level == 0:
            level = 1
        elif level > prev_level + 1:
            level = prev_level + 1
        fixed.append((level, title, page))
        prev_level = level
    return fixed


def to_pymupdf_toc(
    parsed_entries: List[Tuple[int, str, int]],
    *,
    page_offset: int,
    page_count: int,
    max_level: int,
) -> List[TocEntry]:
    toc: List[TocEntry] = []
    seen = set()

    for level, title, printed_page in parsed_entries:
        actual_page = printed_page + page_offset
        if actual_page < 1 or actual_page > page_count:
            print(
                f"[跳过] 页码越界：{title!r} 目录页码={printed_page}, 实际PDF页码={actual_page}",
                file=sys.stderr,
            )
            continue
        if level > max_level:
            continue
        key = (level, title, actual_page)
        if key in seen:
            continue
        seen.add(key)
        toc.append((level, title, actual_page))

    return normalize_levels(toc)


def compact_title_key(title: str) -> str:
    return re.sub(r"\s+", "", normalize_line(title)).lower()


def is_directory_title(title: str) -> bool:
    return bool(re.fullmatch(r"目\s*录|contents|table\s+of\s+contents", normalize_line(title), re.IGNORECASE))


def is_preface_title(title: str) -> bool:
    return bool(
        re.fullmatch(
            r"(?:第\s*[一二三四五六七八九十0-9]+\s*版)?\s*前\s*言|序\s*言|引\s*言",
            normalize_line(title),
        )
    )


def is_appendix_parent_title(title: str) -> bool:
    return bool(re.fullmatch(r"附\s*录", normalize_line(title)))


def is_appendix_child_title(title: str) -> bool:
    return bool(re.match(r"^附\s*录\s*[A-Za-z0-9一二三四五六七八九十零〇]+", normalize_line(title)))


def is_appendix_stop_title(title: str) -> bool:
    return bool(
        re.match(
            r"^(参考文献|索引|致谢|后记|跋|作者简介|主要符号表|常用符号|Contents|References|Bibliography|Index|Acknowledg)",
            normalize_line(title),
            re.IGNORECASE,
        )
    )


def numeric_heading_depth(title: str) -> Optional[int]:
    m = re.match(r"^([0-9]+(?:\.[0-9]+)+)\.?\s+", clean_title(title))
    if not m:
        return None
    return m.group(1).count(".")


def apply_structural_heading_levels(entries: List[Tuple[int, str, int]]) -> List[Tuple[int, str, int]]:
    """
    处理“绪论 / 上篇 / 下篇”这类结构标题。
    它们的缩进和普通章节常不一致，尤其 OCR 时更明显，所以在最终写入前统一修正层级。
    """
    fixed: List[Tuple[int, str, int]] = []
    part_active = False
    prologue_active = False

    for level, title, page in entries:
        t = clean_title(title)

        if is_part_heading(t):
            fixed.append((1, title, page))
            part_active = True
            prologue_active = False
            continue

        if is_prologue_heading(t):
            fixed.append((1, title, page))
            prologue_active = True
            part_active = False
            continue

        if is_appendix_parent_title(t) or is_appendix_stop_title(t):
            part_active = False
            prologue_active = False

        depth = numeric_heading_depth(t)

        if part_active:
            if is_chapter_heading(t):
                level = 2
            elif depth is not None:
                level = min(depth + 2, 6)
            elif level >= 1:
                level = min(level + 1, 6)
        elif prologue_active:
            if depth is not None:
                level = min(depth + 1, 6)
            elif is_chapter_heading(t) or is_part_heading(t):
                prologue_active = False

        fixed.append((level, title, page))

    return fixed


def find_preface_bookmark(doc: "pymupdf.Document", toc_pages: Sequence[int]) -> Optional[TocEntry]:
    if not toc_pages:
        return None
    first_toc = min(toc_pages)
    for pno in range(max(0, first_toc)):
        text = doc[pno].get_text("text", sort=True)
        if not text.strip():
            continue
        for raw in text.splitlines()[:60]:
            title = clean_title(raw)
            if is_preface_title(title):
                title = re.sub(r"\s+", "", title)
                return (1, title, pno + 1)
    return None


def find_preface_bookmark_ocr(
    doc: "pymupdf.Document",
    toc_pages: Sequence[int],
    ocr_engine: Any,
    *,
    ocr_scale: float,
) -> Optional[TocEntry]:
    if not toc_pages:
        return None
    first_toc = min(toc_pages)
    for pno in range(max(0, first_toc)):
        try:
            _img, words = ocr_words_for_page(doc, pno, ocr_engine, scale=ocr_scale, min_score=0.30)
        except Exception:
            continue
        for word in words:
            title = clean_title(word.text)
            if is_preface_title(title):
                return (1, "前言", pno + 1)
    return None


def nest_appendix_children(toc: List[TocEntry]) -> List[TocEntry]:
    fixed: List[TocEntry] = []
    appendix_parent_level: Optional[int] = None

    for level, title, page in toc:
        if is_appendix_parent_title(title):
            appendix_parent_level = level
            fixed.append((level, title, page))
            continue

        if appendix_parent_level is not None and is_appendix_stop_title(title):
            fixed.append((min(level, appendix_parent_level), title, page))
            appendix_parent_level = None
            continue

        if appendix_parent_level is not None and is_appendix_child_title(title):
            fixed.append((min(appendix_parent_level + 1, 6), title, page))
            continue

        if appendix_parent_level is not None and level <= appendix_parent_level:
            appendix_parent_level = None

        fixed.append((level, title, page))

    return fixed


def add_front_matter_bookmarks(
    toc: List[TocEntry],
    doc: "pymupdf.Document",
    toc_pages: Sequence[int],
    *,
    preface_bookmark: Optional[TocEntry] = None,
    max_level: int,
) -> List[TocEntry]:
    result: List[TocEntry] = []
    preface = preface_bookmark or find_preface_bookmark(doc, toc_pages)
    if preface:
        result.append(preface)

    if toc_pages:
        result.append((1, "目录", min(toc_pages) + 1))

    for level, title, page in toc:
        if is_directory_title(title):
            continue
        if preface and is_preface_title(title):
            continue
        result.append((level, title, page))

    result = nest_appendix_children(result)
    result = [(level, title, page) for level, title, page in result if level <= max_level]

    seen = set()
    deduped: List[TocEntry] = []
    for level, title, page in result:
        key = (level, compact_title_key(title), page)
        if key in seen:
            continue
        seen.add(key)
        deduped.append((level, title, page))
    return normalize_levels(deduped)


def auto_find_toc_pages(doc: "pymupdf.Document", scan_first: int = 20, max_toc_pages: int = 8) -> List[int]:
    """
    自动寻找目录页：
    先在前 scan_first 页中找“目录 / Contents”，再向后连续纳入能解析出目录条目的页面。
    找不到则退化为：选择前 scan_first 页中解析条目最多的连续页面。
    """
    page_count = len(doc)
    scan_n = min(scan_first, page_count)

    candidates = []
    for pno in range(scan_n):
        text = doc[pno].get_text("text", sort=True)
        norm = normalize_line(text)
        if re.search(r"目\s*录|table\s+of\s+contents|contents", norm, re.IGNORECASE):
            candidates.append(pno)

    if candidates:
        start = candidates[0]
        result = []
        for pno in range(start, min(start + max_toc_pages, page_count)):
            lines = doc[pno].get_text("text", sort=True).splitlines()
            parsed = parse_entries_from_lines(lines)
            has_toc_word = re.search(
                r"目\s*录|table\s+of\s+contents|contents",
                normalize_line("\n".join(lines)),
                re.IGNORECASE,
            )
            if pno == start or len(parsed) >= 2 or has_toc_word:
                result.append(pno)
            else:
                break
        return result

    # 退化方案：扫描前面页面，找解析条目较多的连续页
    best_start = None
    best_score = 0
    for pno in range(scan_n):
        lines = doc[pno].get_text("text", sort=True).splitlines()
        score = len(parse_entries_from_lines(lines))
        if score > best_score:
            best_score = score
            best_start = pno

    if best_start is None or best_score < 2:
        raise ValueError("没有自动识别到目录页。请用 --toc-pages 手动指定，例如 --toc-pages 2-4。")

    result = []
    for pno in range(best_start, min(best_start + max_toc_pages, page_count)):
        lines = doc[pno].get_text("text", sort=True).splitlines()
        if len(parse_entries_from_lines(lines)) >= 2:
            result.append(pno)
        else:
            break
    return result


def auto_find_toc_pages_ocr(
    doc: "pymupdf.Document",
    ocr_engine: Any,
    *,
    toc_layout: str,
    scan_first: int = 20,
    max_toc_pages: int = 8,
    ocr_scale: float = 3.0,
) -> Tuple[List[int], Dict[int, List[str]]]:
    """用 OCR 在扫描版 PDF 前部寻找目录页，同时缓存已识别文本。"""
    page_count = len(doc)
    scan_n = min(scan_first, page_count)
    cache: Dict[int, List[str]] = {}
    candidates: List[int] = []

    for pno in range(scan_n):
        lines = extract_lines_from_pages_ocr(doc, [pno], ocr_engine, toc_layout=toc_layout, scale=ocr_scale)
        cache[pno] = lines
        norm = normalize_line("\n".join(lines))
        if re.search(r"目\s*录|table\s+of\s+contents|contents", norm, re.IGNORECASE):
            candidates.append(pno)
            break

    if candidates:
        start = candidates[0]
        result: List[int] = []
        for pno in range(start, min(start + max_toc_pages, page_count)):
            if pno not in cache:
                cache[pno] = extract_lines_from_pages_ocr(doc, [pno], ocr_engine, toc_layout=toc_layout, scale=ocr_scale)
            parsed = parse_entries_from_lines(cache[pno])
            has_toc_word = re.search(
                r"目\s*录|table\s+of\s+contents|contents",
                normalize_line("\n".join(cache[pno])),
                re.IGNORECASE,
            )
            if pno == start or len(parsed) >= 2 or has_toc_word:
                result.append(pno)
            else:
                break
        return result, cache

    # 没有识别到“目录”二字时，退化为选择目录条目最多的页面。
    best_start = None
    best_score = 0
    for pno, lines in cache.items():
        score = len(parse_entries_from_lines(lines))
        if score > best_score:
            best_start = pno
            best_score = score

    if best_start is None or best_score < 2:
        raise ValueError("OCR 也没有识别到目录页。请用 --toc-pages 手动指定，例如 --toc-pages 6-9。")

    result = []
    for pno in range(best_start, min(best_start + max_toc_pages, page_count)):
        if pno not in cache:
            cache[pno] = extract_lines_from_pages_ocr(doc, [pno], ocr_engine, toc_layout=toc_layout, scale=ocr_scale)
        if len(parse_entries_from_lines(cache[pno])) >= 2:
            result.append(pno)
        else:
            break
    return result, cache


def infer_page_offset_from_toc(parsed_entries: Sequence[Tuple[int, str, int]], toc_pages: Sequence[int], page_count: int) -> int:
    """
    根据目录位置自动估算页码偏移。
    常见书籍的正文第 1 页紧跟目录最后一页；例如目录页是 PDF 第 6-9 页，
    “第1章 ... 1”实际就是 PDF 第 10 页，所以 offset = 9。
    """
    if not parsed_entries or not toc_pages:
        return 0

    first_content_pdf_page = max(toc_pages) + 2  # 0-based -> 1-based，再加一页到正文
    for _level, title, printed_page in parsed_entries:
        t = clean_title(title)
        is_main_start = bool(
            re.match(r"^第\s*[一二三四五六七八九十百千万零〇0-9]+\s*章", t)
            or re.match(r"^[1一]\.?\s+", t)
            or re.match(r"^1(?:\.\d+)?\s+", t)
        )
        if is_main_start and 1 <= printed_page <= 10:
            offset = first_content_pdf_page - printed_page
            if 0 <= printed_page + offset <= page_count:
                return offset
    return 0


def is_main_content_start(title: str) -> bool:
    t = clean_title(title)
    return bool(
        re.match(r"^第\s*[一二三四五六七八九十百千万零〇0-9]+\s*章", t)
        or re.match(r"^1(?:\.\d+)*\s+", t)
    )


def next_page_not_before(entries: Sequence[Tuple[int, str, int]], start: int, minimum: int) -> Optional[int]:
    for _level, _title, page in entries[start:]:
        if page >= minimum:
            return page
    return None


def repair_ocr_page_sequence(entries: List[Tuple[int, str, int]]) -> List[Tuple[int, str, int]]:
    """
    OCR 容易把 110 读成 10、279 读成 79。目录页码整体应单调不降，
    因此这里补回可能丢失的前导位；补不回时至少不让书签跳回前面几十页。
    """
    repaired: List[Tuple[int, str, int]] = []
    prev_page = 0
    started = False

    for idx, (level, title, page) in enumerate(entries):
        fixed = page
        if is_main_content_start(title):
            started = True
            if fixed > 20 and idx + 1 < len(entries) and entries[idx + 1][2] <= 5:
                fixed = max(1, entries[idx + 1][2])

        if started and prev_page and fixed < prev_page:
            upper_hint = next_page_not_before(entries, idx + 1, prev_page)
            upper = (upper_hint + 3) if upper_hint is not None else (prev_page + 20)
            bases = [10 ** len(str(fixed)), 10, 100, 1000]
            candidates: List[int] = []
            for base in bases:
                for k in range(1, 100):
                    candidate = fixed + k * base
                    if prev_page <= candidate <= upper:
                        candidates.append(candidate)
                    if candidate > upper:
                        break
            fixed = min(candidates, key=lambda value: (value - prev_page, value)) if candidates else prev_page

        repaired.append((level, title, fixed))
        if started:
            prev_page = max(prev_page, fixed)

    return repaired


def build_bookmarks(
    input_pdf: Path,
    output_pdf: Path,
    *,
    toc_pages_spec: Optional[str],
    page_offset: Optional[int],
    toc_layout: str,
    max_level: int,
    dry_run: bool,
    append_existing: bool,
    use_ocr: bool,
    ocr_scale: float,
    scan_first: int,
) -> None:
    doc = pymupdf.open(str(input_pdf))
    doc_closed = False

    try:
        ocr_engine: Any = None
        ocr_cache: Dict[int, List[str]] = {}
        used_ocr = False

        if toc_pages_spec:
            toc_pages = parse_page_range(toc_pages_spec, len(doc))
        else:
            try:
                toc_pages = auto_find_toc_pages(doc, scan_first=scan_first)
            except Exception as text_exc:
                if not use_ocr:
                    raise
                print(f"[提示] 文本方式没有找到目录页：{text_exc}")
                print("[提示] 正在启用 OCR 识别扫描版目录页，首次运行会稍慢。")
                ocr_engine = load_ocr_engine()
                toc_pages, ocr_cache = auto_find_toc_pages_ocr(
                    doc,
                    ocr_engine,
                    toc_layout=toc_layout,
                    scan_first=scan_first,
                    ocr_scale=ocr_scale,
                )
                used_ocr = True

        if used_ocr:
            lines: List[str] = []
            for pno in toc_pages:
                if pno not in ocr_cache:
                    ocr_cache[pno] = extract_lines_from_pages_ocr(
                        doc, [pno], ocr_engine, toc_layout=toc_layout, scale=ocr_scale
                    )
                lines.extend(ocr_cache[pno])
            parsed = parse_entries_from_lines(lines)
        else:
            layout_lines = extract_layout_lines_from_pages(doc, toc_pages, toc_layout=toc_layout)
            parsed = parse_entries_from_layout_lines(layout_lines)
            if len(parsed) < 2:
                lines = extract_lines_from_pages(doc, toc_pages)
                parsed = parse_entries_from_lines(lines)
            if len(parsed) < 2 and use_ocr:
                print("[提示] 目录页没有可提取文字，正在启用 OCR 识别扫描版目录。")
                ocr_engine = load_ocr_engine()
                lines = extract_lines_from_pages_ocr(doc, toc_pages, ocr_engine, toc_layout=toc_layout, scale=ocr_scale)
                parsed = parse_entries_from_lines(lines)
                used_ocr = True

        if used_ocr:
            parsed = repair_ocr_page_sequence(parsed)

        parsed = contextualize_unnumbered_levels(parsed)
        parsed = apply_structural_heading_levels(parsed)

        if page_offset is None:
            page_offset = max(toc_pages) + 1
            print(f"[提示] 未提供页码偏移，默认使用目录最后一页：{page_offset}")

        toc = to_pymupdf_toc(
            parsed,
            page_offset=page_offset,
            page_count=len(doc),
            max_level=max_level,
        )
        preface_bookmark = find_preface_bookmark(doc, toc_pages)
        if preface_bookmark is None and used_ocr and ocr_engine is not None:
            preface_bookmark = find_preface_bookmark_ocr(
                doc,
                toc_pages,
                ocr_engine,
                ocr_scale=ocr_scale,
            )
        toc = add_front_matter_bookmarks(
            toc,
            doc,
            toc_pages,
            preface_bookmark=preface_bookmark,
            max_level=max_level,
        )

        if not toc:
            raise ValueError("没有解析出有效目录条目。可以尝试手动指定 --toc-pages，或检查 PDF 目录是否为扫描图片。")

        print("识别方式：", "OCR（扫描版）" if used_ocr else "PDF文本")
        print("识别到的目录页 PDF 页码：", ", ".join(str(p + 1) for p in toc_pages))
        print(f"识别到 {len(toc)} 条书签：")
        for level, title, page in toc:
            indent = "  " * (level - 1)
            print(f"{indent}- L{level} {title}  -> PDF第 {page} 页")

        if dry_run:
            print("\n--dry-run 已启用：没有写入 PDF。")
            return

        final_toc: List[TocEntry]
        if append_existing:
            final_toc = doc.get_toc(simple=True) + toc
            final_toc = normalize_levels(final_toc)
        else:
            final_toc = toc

        inserted = doc.set_toc(final_toc)
        temp_output = output_pdf.with_name(output_pdf.name + ".tmp")
        if temp_output.exists():
            temp_output.unlink()
        doc.save(str(temp_output), garbage=4, deflate=True)
        doc.close()
        doc_closed = True
        verify_doc = pymupdf.open(str(temp_output))
        try:
            verify_toc_count = len(verify_doc.get_toc(simple=True))
        finally:
            verify_doc.close()
        if verify_toc_count <= 0:
            raise RuntimeError(
                f"生成的临时 PDF 没有检测到书签，已停止覆盖原文件。临时文件：{temp_output}"
            )
        try:
            os.replace(temp_output, output_pdf)
        except PermissionError as exc:
            raise PermissionError(
                f"无法覆盖输出文件：{output_pdf}。通常是它正在被 Adobe、浏览器或网盘同步程序占用。"
                f"请关闭该 PDF 后重试，或换一个 -o 输出文件名。临时文件已保留：{temp_output}"
            ) from exc
        print(f"PDF_TOC_INSERTED={inserted}")
        print(f"\n完成：写入 {inserted} 条书签。")
        print(f"输出文件：{output_pdf}")
    finally:
        if not doc_closed:
            doc.close()


def ensure_output_writable(output_pdf: Path) -> None:
    if output_pdf.exists():
        try:
            with output_pdf.open("r+b"):
                pass
        except OSError as exc:
            raise PermissionError(
                f"无法写入输出文件：{output_pdf}。通常是它正在被 Zotero 阅读器、Adobe 或同步程序占用。"
                "请关闭该 PDF 后重试。"
            ) from exc
        return

    try:
        output_pdf.parent.mkdir(parents=True, exist_ok=True)
        probe = output_pdf.with_name(output_pdf.name + ".write-test")
        with probe.open("wb"):
            pass
        probe.unlink(missing_ok=True)
    except OSError as exc:
        raise PermissionError(f"无法写入输出目录：{output_pdf.parent}") from exc


def make_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="根据手动指定的 PDF 目录页和页码偏移，添加 Adobe Reader 可识别的 PDF 书签。"
    )
    parser.add_argument("input_pdf", help="输入 PDF 文件路径")
    parser.add_argument("-o", "--output", help="输出 PDF 文件路径；不提供时默认在完整文件名后加 _ed.pdf")
    parser.add_argument(
        "--in-place",
        action="store_true",
        help="直接覆盖原 PDF 写入书签。会先写临时文件再替换原文件。",
    )
    parser.add_argument(
        "--toc-pages",
        help="目录页范围，使用 PDF 的实际页码，1-based。例如：11-16 或 2-4,6。默认必填。",
    )
    parser.add_argument(
        "--page-offset",
        type=int,
        help="目录中的页码到 PDF 实际页码的偏移。实际PDF页码 = 目录页码 + offset。不提供时默认使用目录最后一页。",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="启用旧版自动查找目录页和自动估算偏移；不推荐换书时使用。",
    )
    parser.add_argument(
        "--toc-layout",
        choices=("double", "single"),
        default="double",
        help="目录版式：double=左右双栏，single=单栏。默认 double。",
    )
    parser.add_argument(
        "--max-level",
        type=int,
        default=6,
        help="最多保留几级书签，默认 6。比如只要章/节可设为 2。",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印解析到的书签，不写入 PDF。",
    )
    parser.add_argument(
        "--append-existing",
        action="store_true",
        help="保留 PDF 原有书签，并把新书签追加到后面。默认会用新书签替换原有书签。",
    )
    parser.add_argument(
        "--no-ocr",
        action="store_true",
        help="禁用 OCR。默认会在 PDF 没有可提取文字时自动启用 OCR。",
    )
    parser.add_argument(
        "--ocr-scale",
        type=float,
        default=3.0,
        help="扫描版目录页 OCR 渲染倍率，默认 3.0。识别不准可试 3.5 或 4.0。",
    )
    parser.add_argument(
        "--scan-first",
        type=int,
        default=20,
        help="自动查找目录页时扫描 PDF 前多少页，默认 20。",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = make_arg_parser()
    args = parser.parse_args(argv)

    input_pdf = Path(args.input_pdf).expanduser().resolve()
    if not input_pdf.exists() and input_pdf.suffix == "":
        pdf_with_suffix = input_pdf.with_suffix(".pdf")
        if pdf_with_suffix.exists():
            input_pdf = pdf_with_suffix
    if not input_pdf.exists():
        print(f"输入文件不存在：{input_pdf}", file=sys.stderr)
        return 2
    if input_pdf.suffix.lower() != ".pdf":
        print("输入文件应为 PDF。", file=sys.stderr)
        return 2

    if args.in_place and args.output:
        print("--in-place 和 -o/--output 不能同时使用。", file=sys.stderr)
        return 2

    if args.in_place:
        output_pdf = input_pdf
    elif args.output:
        output_pdf = Path(args.output).expanduser().resolve()
    else:
        output_pdf = input_pdf.with_name(input_pdf.name + "_ed.pdf")

    if output_pdf == input_pdf and not args.dry_run and not args.in_place:
        print("为避免覆盖原文件，请指定不同的输出文件名。", file=sys.stderr)
        return 2

    if not args.auto:
        if not args.toc_pages:
            print("请手动提供目录页范围，例如：--toc-pages 11-16", file=sys.stderr)
            return 2
        page_offset: Optional[int] = args.page_offset
    elif args.page_offset is None:
        page_offset = None
    else:
        page_offset = args.page_offset

    try:
        if not args.dry_run:
            ensure_output_writable(output_pdf)
        build_bookmarks(
            input_pdf,
            output_pdf,
            toc_pages_spec=args.toc_pages if not args.auto or args.toc_pages else None,
            page_offset=page_offset,
            toc_layout=args.toc_layout,
            max_level=args.max_level,
            dry_run=args.dry_run,
            append_existing=args.append_existing,
            use_ocr=not args.no_ocr,
            ocr_scale=args.ocr_scale,
            scan_first=args.scan_first,
        )
        return 0
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    exit_code = main()
    sys.stdout.flush()
    sys.stderr.flush()
    # RapidOCR / onnxruntime can leave worker threads alive after work is done.
    # Force process termination so GUI callers do not wait forever after success.
    os._exit(exit_code)
