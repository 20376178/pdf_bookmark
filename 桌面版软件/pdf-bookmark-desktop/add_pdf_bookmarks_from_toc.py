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
from collections import Counter
import io
import os
import re
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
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
    r"|part\s+(?:[ivxlcdm0-9]+|one|two|three|four|five|six|seven|eight|nine|ten|[A-Z])\b"
    r"|chapter\s+(?:[ivxlcdm0-9]+|one|two|three|four|five|six|seven|eight|nine|ten)\b"
    r"|section\s+\d+(?:\.\d+)*"
    r"|[0-9]+(?:\s*\.\s*[0-9]+)*\.?"
    r"|项目\s*\d+"
    r"|任务\s*\d+(?:\s*\.\s*\d+)*"
    r"|学习目标|项目概述|项目自测题|项目拓展"
    r"|任务陈述|知识准备|任务实施|任务总结"
    r"|[一二三四五六七八九十]+[、.．]"
    r"|绪论|上篇|中篇|下篇|第\s*[一二三四五六七八九十百千万零〇0-9]+\s*篇"
    r"|附录\s*[A-Za-z0-9一二三四五六七八九十零〇]*|appendix\s*[A-Za-z0-9]*"
    r"|前言|下标符号说明|本章小结|习题|习题与思考题|主要符号表"
    r"|摘要|摘\s*要|ABSTRACT|Abstract|参考文献|References|Bibliography|致谢|Acknowledg(?:e)?ments?"
    r"|Preface|Foreword|Introduction|Prologue|Epilogue|Glossary|Index|Notes|Further\s+Reading|Suggested\s+Readings?"
    r")"
    ,
    re.IGNORECASE,
)

# 有些中文 PDF 的目录文本抽取顺序是：
#   2. 2    30    抽水蓄能电站原理
# 而不是“标题 …… 30”。这里兼容这种“章节号 页码 标题”的格式。
LINE_NUMBER_PAGE_TITLE_RE = re.compile(
    rf"^(?P<num>\d+(?:\.\d+)+)\s+(?P<page>\d{{1,5}})\s+(?P<title>.+?)\s*(?:[{LEADER_CHARS}\s]+)?$"
)

# 兼容“1第1章 储能概述 ……” / “103第4章 电化学储能 ……”。
LINE_PAGE_PREFIX_CHAPTER_RE = re.compile(
    rf"^(?P<page>\d{{1,5}})\s*(?P<title>(?:第\s*[一二三四五六七八九十百千万零〇0-9]+\s*[章节篇部分]|chapter\s+(?:[ivxlcdm0-9]+|one|two|three|four|five|six|seven|eight|nine|ten)\b|part\s+(?:[ivxlcdm0-9]+|one|two|three|four|five|six|seven|eight|nine|ten|[A-Z])\b|appendix\s*[A-Za-z0-9]*).+?)\s*(?:[{LEADER_CHARS}\s]+)?$",
    re.IGNORECASE,
)

# 兼容“97 习题 ……” / “100 参考文献 ……” / “101 主要符号表 ……”。
LINE_PAGE_PREFIX_TITLE_RE = re.compile(
    rf"^(?P<page>\d{{1,5}})\s+(?P<title>习题|习题与思考题|参考文献|主要符号表|本章小结|前言|推荐序[一二三四五六七八九十0-9]*|Preface|Foreword|Introduction|Prologue|Epilogue|References|Bibliography|Index|Glossary|Acknowledg(?:e)?ments?|Notes|Further\s+Reading|Suggested\s+Readings?)\s*(?:[{LEADER_CHARS}\s]+)?$",
    re.IGNORECASE,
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

CHINESE_NUM = r"[零〇一二三四五六七八九十百千万两]+"
ARABIC_TITLE = re.compile(
    r"^(\d+(?:\.\d+)*)(?:[.)、]?\s+|[.)、](?=[^\W\d_])|(?=[\u3400-\u9fff]))(?=\S)"
)
CANONICAL_ROMAN = re.compile(r"M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})")


def roman_to_int(s: str) -> Optional[int]:
    """把罗马数字转为整数；失败则返回 None。"""
    s = unicodedata.normalize("NFKC", s).strip().upper()
    if not s or not CANONICAL_ROMAN.fullmatch(s):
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
    token = normalize_line(token)
    if token.isdigit():
        return int(token)
    return roman_to_int(token)


def ordinal_level(title: str) -> Optional[int]:
    text = normalize_title_numbering(title)
    number = ARABIC_TITLE.match(text)
    if number:
        return min(number[1].count(".") + 1, 6)
    if re.match(rf"^\({CHINESE_NUM}\)\s*\S", text):
        return 2
    if re.match(r"^\(\d+\)\s*\S", text):
        return 3
    in_parens = re.match(r"^\(([IVXLCDMivxlcdm]+)\)\s*(?=\S)", text)
    if in_parens and roman_to_int(in_parens[1]):
        return 2
    if re.match(rf"^{CHINESE_NUM}[、.]\s*\S", text):
        return 1
    roman = re.match(r"^([IVXLCDMivxlcdm]+)([.、)]\s*|\s+)(?=\S)", text)
    if roman and (roman[1].isupper() or roman[2].strip()) and roman_to_int(roman[1]):
        return 1
    return None


def infer_level(title: str) -> int:
    """
    根据标题编号推断书签层级：
      第1章 / 1 / 参考文献 -> 1级
      1.1 -> 2级
      1.1.1 -> 3级
    """
    t = normalize_title_numbering(title)

    explicit = ordinal_level(t)
    if explicit is not None:
        return explicit
    if re.match(r"^项目\s*\d+", t):
        return 1
    if re.match(r"^(学习目标|项目概述|项目自测题|项目拓展)", t):
        return 2
    if re.match(r"^任务\s*\d+(?:\.\d+)*", t):
        return 2
    if is_part_heading(t) or re.match(r"^绪论$", t):
        return 1
    if re.match(r"^(chapter|book)\s+(?:[ivxlcdm0-9]+|one|two|three|four|five|six|seven|eight|nine|ten)\b", t, re.IGNORECASE):
        return 1
    section = re.match(r"^section\s+(\d+(?:\.\d+)*)\b", t, re.IGNORECASE)
    if section:
        return max(2, min(section[1].count(".") + 1, 6))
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
    if re.match(r"^appendix\s+[A-Za-z0-9]", t, re.IGNORECASE):
        return 2
    if re.match(
        r"^(前言|下标符号说明|附录|摘要|摘 要|ABSTRACT|Abstract|References|Bibliography|致谢|Acknowledg|Preface|Foreword|Introduction|Prologue|Epilogue|Glossary|Index|Notes|Further\s+Reading|Suggested\s+Readings?)",
        t,
        re.IGNORECASE,
    ):
        return 1

    return 1


def has_heading_prefix(title: str) -> bool:
    title = clean_title(title)
    return bool(HEADING_PREFIX_RE.match(title) or ordinal_level(title) is not None)


def is_part_heading(title: str) -> bool:
    t = clean_title(title)
    return bool(
        re.match(r"^(上|中|下|前|后)\s*[篇编部卷]", t)
        or re.match(r"^第\s*[一二三四五六七八九十百千万零〇0-9]+\s*[篇编部卷]", t)
        or re.match(
            r"^part\s+(?:[ivxlcdm0-9]+|one|two|three|four|five|six|seven|eight|nine|ten|[A-Z])\b",
            t,
            re.IGNORECASE,
        )
    )


def is_prologue_heading(title: str) -> bool:
    return bool(re.fullmatch(r"绪\s*论|概\s*论|导\s*论|introduction|prologue", clean_title(title), re.IGNORECASE))


def is_chapter_heading(title: str) -> bool:
    t = clean_title(title)
    return bool(
        re.match(r"^第\s*[一二三四五六七八九十百千万零〇0-9]+\s*章", t)
        or re.match(
            r"^chapter\s+(?:[ivxlcdm0-9]+|one|two|three|four|five|six|seven|eight|nine|ten)\b",
            t,
            re.IGNORECASE,
        )
    )


def parse_toc_heading_without_page(line: str) -> Optional[Tuple[int, str]]:
    """识别目录中无独立页码的标题，用于跳过而不是继承下一条页码。"""
    title = clean_title(line)
    if not title or should_skip_line(title) or is_directory_title(title):
        return None
    if parse_toc_line_title_page(title, allow_plain_unprefixed=True):
        return None
    if is_part_heading(title) or is_prologue_heading(title) or is_preface_title(title):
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
    project_seen = False

    for level, title, page in entries:
        title_clean = clean_title(title)
        prefixed = has_heading_prefix(title_clean)
        if re.match(r"^项目\s*\d+", title_clean):
            project_seen = True
        elif is_chapter_heading(title_clean) or is_part_heading(title_clean):
            project_seen = False
        if not prefixed and project_seen and fixed:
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
    if not any(ch.isalpha() for ch in t) or roman_to_int(t):
        return False
    if require_heading_prefix and not has_heading_prefix(t):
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
    # 没有点线的情况下更容易误判，要求行首更像章节标题
    no_leader = not LINE_WITH_LEADER_RE.match(line)
    if no_leader and not allow_plain_unprefixed and not has_heading_prefix(title):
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
            or is_chapter_heading(title)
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
                    # 无页码结构标题只作为视觉分隔，不生成书签，也不继承下一条页码。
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


def recognize_ocr_crops(ocr_engine: Any, crops: Sequence[Any]) -> List[Tuple[str, float]]:
    """兼容不同 rapidocr-onnxruntime 版本的文字识别接口。"""
    if hasattr(ocr_engine, "text_recognizer"):
        results, _elapsed = ocr_engine.text_recognizer(crops)
        return list(results or [])
    if hasattr(ocr_engine, "text_rec"):
        results, _elapsed = ocr_engine.text_rec(crops)
        return list(results or [])

    results: List[Tuple[str, float]] = []
    for crop in crops:
        raw, _elapsed = ocr_engine(crop, use_det=False, use_cls=False, use_rec=True)
        if raw and len(raw[0]) >= 2:
            item = raw[0]
            if len(item) >= 3:
                results.append((str(item[1]), float(item[2])))
            else:
                results.append((str(item[0]), float(item[1])))
        else:
            results.append(("", 0.0))
    return results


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

    results = recognize_ocr_crops(ocr_engine, crops)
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


def unexplained_page_labels(img, centers, split_x, confirmed, median_height):
    """Flag visible title-and-label bands that have no corresponding parsed row."""
    import numpy as np
    from PIL import Image

    if not centers or median_height < 5:
        return False
    scale = min(1.0, 24 / median_height, 3200 / max(img.size))
    gray = img.convert("L")
    if scale < 1:
        gray = gray.resize(tuple(max(1, round(size * scale)) for size in img.size), Image.Resampling.BILINEAR)
    pixels = np.asarray(gray)
    background = np.percentile(pixels[::10, ::10], 85)
    ink = pixels < min(205, background - 42)
    height, width = ink.shape
    text_height = median_height * scale
    body_top, body_end = round(height * 0.075), round(height * 0.915)
    split = round(split_x * scale)

    def runs(active, gap=0):
        indexes = np.flatnonzero(active)
        if not len(indexes):
            return []
        breaks = np.flatnonzero(np.diff(indexes) > gap + 1) + 1
        return [(part[0], part[-1] + 1) for part in np.split(indexes, breaks)]

    def has_label_and_title(row, left, center, right):
        x0 = max(left, round(center - 4.5 * text_height))
        x1 = min(right, round(center + 4.5 * text_height))
        # Exclude dotted leaders and horizontal rules when locating the label.
        strokes = row[:, x0:x1].sum(axis=0) >= max(2, round(0.27 * len(row)))
        for start, stop in runs(strokes, round(0.30 * text_height)):
            label_left, label_end = x0 + start, x0 + stop
            label_width = label_end - label_left
            if not 0.08 * text_height <= label_width <= 2.8 * text_height:
                continue
            if abs((label_left + label_end) / 2 - center) > 1.1 * text_height:
                continue
            margin = round(text_height)
            if strokes[max(0, start - margin):start].any() or strokes[stop:stop + margin].any():
                continue
            fill = row[:, label_left:label_end].mean()
            if fill < 0.075 or (fill > 0.80 and label_width > 0.28 * text_height):
                continue
            title = row[:, left + margin:label_left - margin]
            title_strokes = runs(title.sum(axis=0) >= max(2, round(0.28 * len(row))))
            if len(title_strokes) >= 2 and title_strokes[-1][1] - title_strokes[0][0] >= 1.15 * text_height:
                return True
        return False

    for column, raw_center in centers.items():
        center = raw_center * scale
        left = split if column == 1 else 0
        right = width
        if column == 0 and 1 in centers:
            right = min(width, max(split, round(center + 1.7 * text_height)))
        if not left + 4 * text_height < center < right:
            continue
        x0 = max(left, round(center - 1.8 * text_height))
        x1 = min(right, round(center + 1.8 * text_height))
        strip = ink[body_top:body_end, x0:x1]
        # A vertical rule through the strip should not join all labels into one band.
        strip = strip[:, strip.mean(axis=0) < 0.55]
        active = strip.sum(axis=1) >= max(1, round(text_height * 0.07))
        known = sorted(y * scale for col, y in confirmed if col == column)
        gaps = [b - a for a, b in zip(known, known[1:]) if 1.1 * text_height < b - a < 0.15 * height]
        reach = min(0.18 * height, max(5.5 * text_height, 2.2 * np.median(gaps) if gaps else 0))
        unexplained = []
        for start, stop in runs(active, round(text_height * 0.08)):
            if not 0.40 * text_height <= stop - start <= 1.55 * text_height:
                continue
            y = body_top + (start + stop) / 2
            distance = min((abs(y - other) for other in known), default=float("inf"))
            if distance <= 0.78 * text_height:
                continue
            if has_label_and_title(ink[body_top + start:body_top + stop], left, center, right):
                if distance <= reach:
                    return True
                unexplained.append(y)
        # Without a nearby known line, require repeated title-and-label geometry.
        for first, middle, last in zip(unexplained, unexplained[1:], unexplained[2:]):
            gap1, gap2 = middle - first, last - middle
            if max(gap1, gap2) <= 8 * text_height and min(gap1, gap2) >= 0.5 * max(gap1, gap2):
                return True
    return False


class CheckedOcrLines(list):
    """Carry the visual audit with cached page text from automatic TOC discovery."""

    def __init__(self):
        super().__init__()
        self.issues = set()


def extract_lines_from_pages_ocr(
    doc: "pymupdf.Document",
    pages_0_based: Sequence[int],
    ocr_engine: Any,
    *,
    toc_layout: str,
    scale: float = 3.0,
    min_score: float = 0.30,
    anchors: Sequence[PrintedTocRow] = (),
    issues: Optional[set] = None,
) -> List[str]:
    lines = CheckedOcrLines()
    for pno in pages_0_based:
        img, words = ocr_words_for_page(doc, pno, ocr_engine, scale=scale, min_score=min_score)
        page_lines, split_x, med_h = group_ocr_words_to_lines(words, img.width, img.height, toc_layout=toc_layout)
        centers = ocr_page_number_centers(words, img.width, split_x, toc_layout=toc_layout)
        # Use the book's own page column when isolated one-digit labels are too
        # small for the full-page detector, or sit well inside the right margin.
        page_words = doc[pno].get_text("words")
        for col in centers:
            left, right = (split_x if col else 0), (split_x if not col and toc_layout == "double" else img.width)
            candidates = [((w[0] + w[2]) / 2 * scale) for w in page_words
                          if left + (right - left) * .47 < (w[0] + w[2]) / 2 * scale < right
                          and re.fullmatch(PAGE_TOKEN_RE, w[4])]
            if len(candidates) >= 2:
                cluster = max(([x for x in candidates if abs(x - center) <= med_h]
                               for center in candidates), key=lambda group: (len(group), median(group)))
                if len(cluster) >= 2:
                    centers[col] = median(cluster)

        anchored = {}
        for index, line in enumerate(page_lines):
            neighboring = [row for row in anchors if row.col == line.col
                           and abs(line.y / scale - row.y) < row.height * .70]
            if neighboring:
                anchored[index] = min(neighboring, key=lambda row: abs(line.y / scale - row.y))
        # Nearby title boxes can share a candidate anchor; only the closest
        # one confirms that row. This also preserves real consecutive duplicates.
        closest = {}
        for index, row in anchored.items():
            current = closest.get(id(row))
            if current is None or abs(page_lines[index].y / scale - row.y) < abs(page_lines[current].y / scale - row.y):
                closest[id(row)] = index
        anchored = {index: anchored[index] for index in closest.values()}
        # Row geometry already supplies a trustworthy printed page at an anchor.
        # OCR-only rows still need a read of the independent page-number column.
        recognize_page_numbers_for_lines(img, [line for i, line in enumerate(page_lines) if i not in anchored],
                                         centers, ocr_engine, median_height=med_h)
        confirmed = []
        for index, line in enumerate(page_lines):
            if index in anchored:
                row = anchored[index]
                same_line = [w for w in words if abs(w.yc - line.y) < max(4, line.h * .60)]
                title_words = sorted((w for w in same_line if row.left * scale - 2 <= w.xc < row.title_end * scale),
                                     key=lambda w: w.x0)
                seen_title = clean_title(" ".join(w.text for w in title_words))
                if looks_like_toc_title(row.title) and looks_like_toc_title(seen_title):
                    score, disputed = _title_match(_comparable_title(row.title), _comparable_title(seen_title), True)
                    if not score or disputed:
                        lines.issues.add("title_conflict")
                label_words = [w for w in same_line if abs(w.xc - centers[line.col]) < med_h
                               and w.score >= .75 and re.fullmatch(PAGE_TOKEN_RE, w.text)]
                if label_words:
                    label = min(label_words, key=lambda w: abs(w.xc - centers[line.col]))
                    if page_token_to_int(label.text) not in (None, row.printed):
                        lines.issues.add("page_conflict")
                title = row.title if looks_like_toc_title(row.title) else clean_title(line.text)
                text = f"{title} ...... {row.printed}"
            else:
                text = replace_or_append_page_number(line.text, line.page_num, line.page_score)
                # The crop was centered on the page column. Its label also
                # validates leaderless and unnumbered titles such as "Preface".
                if line.page_num and line.page_score >= .50:
                    label = re.search(r"\s+(\d{1,5})$", text)
                    if label and int(label[1]) == line.page_num:
                        text = f"{text[:label.start()].rstrip()} ...... {line.page_num}"
            lines.append(text)
            if parse_toc_line(text):
                confirmed.append((line.col, line.y))
        confirmed.extend((row.col, row.y * scale) for row in anchors if looks_like_toc_title(row.title))
        if unexplained_page_labels(img, centers, split_x, confirmed, med_h):
            lines.issues.add("unreadable_rows")
    if issues is not None:
        issues.update(lines.issues)
    return lines


@dataclass
class PrintedTocRow:
    col: int
    y: float
    height: float
    left: float
    title_end: float
    printed: int
    title: str
    source_hint: str
    needs_ocr: bool


def printed_toc_rows(page: "pymupdf.Page", toc_layout: str) -> List[PrintedTocRow]:
    """Locate the printed page and title independently of PDF text-stream order."""
    words = page.get_text("words")
    leaders = [(i, w) for i, w in enumerate(words) if re.fullmatch(rf"[{LEADER_CHARS}]{{3,}}", normalize_line(w[4]))]
    links = [link["from"] for link in page.get_links() if link["kind"] == pymupdf.LINK_GOTO and link.get("page", -1) >= 0]
    if not leaders and not links:
        return []
    page_tokens = [(i, w) for i, w in enumerate(words) if re.fullmatch(PAGE_TOKEN_RE, normalize_line(w[4]))]
    images = [pymupdf.Rect(im["bbox"]) for im in page.get_image_info()]
    split = detect_two_column_split_x(words, page.rect.width) if toc_layout == "double" else page.rect.width
    anchors = []
    known_pages = set()
    for index, leader in leaders:
        x0, y0, x1, y1 = leader[:4]
        y = (y0 + y1) / 2
        h = max(3.0, y1 - y0)
        col = int(x0 >= split)
        right_edge = page.rect.width if col else split
        tails = [(j, w) for j, w in page_tokens if x1 - 2 <= w[0] < right_edge
                 and abs((w[1] + w[3]) / 2 - y) < h * 0.65]
        if not tails:
            continue
        j, tail = min(tails, key=lambda item: abs(item[1][0] - x1))
        point = pymupdf.Point((tail[0] + tail[2]) / 2, y)
        cover = [r for r in links if r.contains(point) and r.height <= max(60, h * 4)]
        link = min(cover, key=lambda r: r.get_area()) if cover else None
        anchors.append((index, j, tail, y, h, x0, link, col))
        known_pages.add(j)
    # Some linked tables have no dotted leaders. The rightmost printed label
    # still gives a reliable row boundary when the link covers the whole row.
    for link in links:
        if link.height > 60 or link.width < page.rect.width * 0.17:
            continue
        tails = [(j, w) for j, w in page_tokens if link.x1 - max(12, link.width * 0.16) <= w[0]
                 and link.contains(pymupdf.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2))]
        if tails:
            j, tail = max(tails, key=lambda item: item[1][0])
            if j not in known_pages:
                anchors.append((j, j, tail, (tail[1] + tail[3]) / 2, max(3, tail[3] - tail[1]),
                                tail[0] - 1, link, int(link.x0 >= split)))
                known_pages.add(j)

    rows: List[PrintedTocRow] = []
    previous_page_index = -1
    for index, j, tail, y, h, x0, link, col in sorted(anchors, key=lambda item: item[0]):
        printed = page_token_to_int(tail[4])
        if not printed:
            continue
        left = link.x0 if link is not None else (split if col else page.rect.x0)
        title_words = sorted((w for w in words if left - 1 <= (w[0] + w[2]) / 2 < x0
                              and abs((w[1] + w[3]) / 2 - y) < h * 0.65), key=lambda w: w[0])
        title = clean_title(" ".join(w[4] for w in title_words))
        title = re.sub(r"(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])", "", title)
        image_starts = [im.x0 for im in images if 1 < im.height <= h * 2.5 and left - 1 <= im.x0 < x0
                        and abs((im.y0 + im.y1) / 2 - y) < h * 0.65]
        # A text layer can contain just the English part of an image-backed title.
        missing = not looks_like_toc_title(title) or bool(image_starts)
        if link is None and (title_words or image_starts):
            left = max(left, min([w[0] for w in title_words] + image_starts) - 1.5)
        hint = ""
        if missing and index > previous_page_index + 1:
            before = words[max(previous_page_index + 1, index - 12):index]
            # Some tagged PDFs paint a number/Latin acronym outside the row. Only
            # retain detailed spelling if it later agrees with the visible crop.
            trailing = [w[4] for w in before if w[5:7] == before[-1][5:7]]
            start = next((k for k, word in enumerate(trailing) if re.match(r"^\d", word)), None)
            if start is not None:
                hint = " ".join(trailing[start:])
        rows.append(PrintedTocRow(col, y, h, left, x0, printed, title, hint, missing))
        previous_page_index = j
    return rows


def reconcile_crop_title(title: str, hint: str) -> str:
    title = clean_title(title)
    number = re.match(r"^(\d+(?:\.\d+)*)\s*(?=[^\d.])", title)
    if number is None:
        return title
    body = title[number.end():].strip()
    hint_num = re.match(r"^(\d+(?:\.\d+)*)\s*", hint)
    if hint_num and hint_num[1] == number[1]:
        native = hint[hint_num.end():].strip()
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9 ]*", native):
            # OCR commonly swaps zero and O, and I and lowercase l. Only restore
            # whole tokens seen in both sources, never insert unseen title text.
            def fingerprint(text: str) -> str:
                return text.replace(" ", "").lower().translate(str.maketrans({"0": "o", "l": "i"}))

            def restore(match: re.Match) -> str:
                return native if fingerprint(match[0]) == fingerprint(native) else match[0]

            body = re.sub(r"[A-Za-z][A-Za-z0-9]*(?: +[A-Za-z0-9]+)*", restore, body)
    return f"{number[1]} {body}"


def complete_row_titles(doc, pno, rows, engine, scale) -> None:
    import numpy as np
    from PIL import ImageOps

    img, _array = render_page_for_ocr(doc, pno, scale)
    crops = []
    jobs = []
    for row in rows:
        if not row.needs_ocr or row.title_end <= row.left + 2:
            continue
        box = (row.left, row.y - row.height * 0.8, row.title_end + 0.7, row.y + row.height * 0.8)
        crop = img.crop(tuple(round(v * scale) for v in box))
        # Whitespace before the title varies with the source's left margin.
        ink = ImageOps.grayscale(crop).point(lambda v: 255 if v < 155 else 0).getbbox()
        if ink is None:
            continue
        crop = crop.crop((max(0, ink[0] - round(scale)), 0, min(crop.width, ink[2] + round(scale)), crop.height))
        crops.append(np.asarray(crop))
        jobs.append(row)
    if crops:
        for row, (text, score) in zip(jobs, recognize_ocr_crops(engine, crops)):
            candidate = reconcile_crop_title(text, row.source_hint)
            if score >= 0.40 and looks_like_toc_title(candidate):
                row.title = candidate


_OUTLINE_DECIMAL = r"\d+(?:\s*\.\s*\d+)*"
_OUTLINE_CHINESE = r"[零〇一二三四五六七八九十百千万两]+"
_OUTLINE_PREFIX = re.compile(
    rf"^(?:第\s*(?P<chinese>\d+|{_OUTLINE_CHINESE})\s*[章节篇编部卷]"
    rf"|(?:chapter|section|part|book)\s+(?P<english>{_OUTLINE_DECIMAL}|[ivxlcdm]+)\b"
    rf"|\((?P<paren>{_OUTLINE_DECIMAL}|{_OUTLINE_CHINESE}|[ivxlcdm]+)\)"
    rf"|(?P<list_number>{_OUTLINE_CHINESE})\s*[、.]"
    rf"|(?P<joined>\d+(?:\.\d+)+)(?=[a-z])"
    rf"|(?P<arabic>{_OUTLINE_DECIMAL})(?=\s|[)、:]|\.(?!\d)|[\u3400-\u9fff]|$)"
    rf"|(?P<roman>[ivxlcdm]+)[.)、]\s*)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class _ComparableTitle:
    key: str
    number: str
    body: str
    digits: tuple[str, ...]


def _comparable_title(text: str) -> _ComparableTitle:
    def key(s):
        return "".join(c for c in s.casefold() if c.isalnum())

    text = unicodedata.normalize("NFKC", text).strip()
    match = _OUTLINE_PREFIX.match(text)
    number = re.sub(r"\s+", "", match[match.lastgroup]).casefold() if match else ""
    body = key(text[match.end():] if match else text)
    return _ComparableTitle(key(text), number, body, tuple(re.findall(r"\d+", body)))


def _title_match(left: _ComparableTitle, right: _ComparableTitle, same_page: bool) -> tuple[int, bool]:
    """Score an alignment; the flag identifies titles that warrant a manual check."""
    same_number = bool(left.number and left.number == right.number)
    if left.number and right.number and left.number != right.number:
        return 0, False
    if left.key and left.key == right.key:
        return 120, False
    if left.body and left.body == right.body:
        return 112, False
    if not left.body or not right.body:
        return (51, True) if same_number and same_page else (0, False)
    if not same_number and left.digits and right.digits and left.digits != right.digits:
        return 0, False
    shorter = min(len(left.body), len(right.body))
    if not same_number and shorter < 3:
        return 0, False
    ratio = SequenceMatcher(None, left.body, right.body, autojunk=False).ratio()
    if same_number:
        if ratio >= 0.73:
            return 99, False
        if same_page or ratio >= 0.58:
            return 44 + int(30 * ratio), True
        return 0, False
    threshold = 0.78 if same_page and shorter >= 4 else 0.85
    return (71 + int(20 * ratio), False) if ratio >= threshold else (0, False)


def merge_toc_rows(native_rows: Sequence[TocEntry], visual_rows: Sequence[TocEntry]):
    """Align occurrences in reading order and keep native spelling and page labels."""
    n, m = len(native_rows), len(visual_rows)
    if not n:
        return list(visual_rows), m, set()
    if not m:
        return list(native_rows), 0, {"unmatched_native"}
    native_titles = [_comparable_title(row[1]) for row in native_rows]
    visual_titles = [_comparable_title(row[1]) for row in visual_rows]

    # Dynamic programming aligns repeated headings one occurrence at a time.
    native_only, visual_only, matched, disputed = 1, 2, 3, 4
    steps = [bytearray(m) for _ in range(n)]
    below = [0] * (m + 1)
    for i in reversed(range(n)):
        scores = [0] * (m + 1)
        native_page = native_rows[i][2]
        for j in reversed(range(m)):
            visual_page = visual_rows[j][2]
            skip_native, skip_visual = below[j], scores[j + 1]
            if skip_native > skip_visual or (skip_native == skip_visual and native_page <= visual_page):
                best, step = skip_native, native_only
            else:
                best, step = skip_visual, visual_only
            score, conflict = _title_match(native_titles[i], visual_titles[j], native_page == visual_page)
            if score:
                bonus = 18 if native_page == visual_page else max(0, 5 - abs(native_page - visual_page))
                pair = below[j + 1] + score + bonus
                if pair >= best:
                    best, step = pair, disputed if conflict else matched
            scores[j], steps[i][j] = best, step
        below = scores

    merged = []
    issues = set()
    i = j = added = 0
    while i < n and j < m:
        step = steps[i][j]
        if step == visual_only:
            merged.append(visual_rows[j])
            added += 1
            j += 1
            continue
        merged.append(native_rows[i])
        if step == native_only:
            issues.add("unmatched_native")
        else:
            if native_rows[i][2] != visual_rows[j][2]:
                issues.add("page_conflict")
            if step == disputed:
                issues.add("title_conflict")
            j += 1
        i += 1
    if i < n:
        merged.extend(native_rows[i:])
        issues.add("unmatched_native")
    merged.extend(visual_rows[j:])
    return merged, added + m - j, issues


@dataclass
class TocPageCheck:
    page: int
    native_count: int
    ocr_count: Optional[int]
    added: int
    issues: Tuple[str, ...]


def entries_at_anchors(pno, lines, rows):
    for row in rows:
        lines = [line for line in lines if line.col != row.col or abs(line.y - row.y) > row.height * 0.68]
        if looks_like_toc_title(row.title):
            lines.append(TextLayoutLine(pno, row.col, row.left, row.y,
                                        row.title_end, row.height, f"{row.title} ...... {row.printed}"))
    return parse_entries_from_layout_lines(lines)


def extract_review_entries(
    doc: "pymupdf.Document", toc_pages: Sequence[int], *, toc_layout: str, use_ocr: bool,
    ocr_scale: float, ocr_engine: Any = None, ocr_cache: Optional[Dict[int, List[str]]] = None,
    page_checks: Optional[List[TocPageCheck]] = None,
) -> Tuple[List[TocEntry], str]:
    result: List[TocEntry] = []
    methods = set()
    engine_unavailable = False
    for pno in toc_pages:
        page = doc[pno]
        page_method = "PDF 文本"
        lines = extract_layout_lines_from_page(page, pno, toc_layout=toc_layout)
        # Page numbers standing alone and repeated running heads do not belong
        # to the directory; especially avoid merging them into the first item.
        lines = [line for line in lines if 0.035 * page.rect.height < line.y < 0.965 * page.rect.height
                 and not re.fullmatch(PAGE_TOKEN_RE, normalize_line(line.text))]
        rows = printed_toc_rows(page, toc_layout)
        entries = entries_at_anchors(pno, lines, rows)
        if not rows and len(entries) < 2:
            plain = parse_entries_from_lines(extract_text_lines_from_page(page))
            if len(plain) > len(entries):
                entries = plain
        native_count = len(entries)
        ocr_count = None
        issues = set()
        cached = ocr_cache is not None and pno in ocr_cache
        crop_titles = any(row.needs_ocr for row in rows)
        if use_ocr:
            if ocr_engine is None and not engine_unavailable and (not cached or crop_titles):
                try:
                    ocr_engine = load_ocr_engine()
                except (ImportError, RuntimeError, OSError):
                    engine_unavailable = True
            if ocr_engine is not None or cached:
                try:
                    if crop_titles and ocr_engine is not None:
                        complete_row_titles(doc, pno, rows, ocr_engine, ocr_scale)
                        entries = entries_at_anchors(pno, lines, rows)
                        methods.add("目录行 OCR")
                    if cached:
                        ocr_lines = ocr_cache[pno]
                        issues.update(getattr(ocr_lines, "issues", ()))
                    else:
                        ocr_lines = extract_lines_from_pages_ocr(doc, [pno], ocr_engine, toc_layout=toc_layout,
                                                                 scale=ocr_scale, anchors=rows, issues=issues)
                    visual = parse_entries_from_lines(ocr_lines)
                    ocr_count = len(visual)
                    entries, added, differences = merge_toc_rows(entries, visual)
                    issues.update(differences)
                    if added:
                        page_method = "整页 OCR"
                except (ImportError, RuntimeError, OSError):
                    issues.add("ocr_unavailable")
            if engine_unavailable and (not cached or crop_titles):
                issues.add("ocr_unavailable")
        else:
            issues.add("unchecked")
        if len(entries) < len(rows) or any(not looks_like_toc_title(row.title) for row in rows):
            issues.add("unreadable_rows")
        if len(entries) > native_count:
            issues.add("ocr_added")
        if not entries:
            issues.add("no_entries")
        if page_checks is not None:
            page_checks.append(TocPageCheck(pno + 1, native_count, ocr_count, max(0, len(entries) - native_count),
                                            tuple(sorted(issues))))
        methods.add(page_method)
        result.extend(entries)
    result = apply_structural_heading_levels(contextualize_unnumbered_levels(result))
    return result, " + ".join(s for s in ("PDF 文本", "目录行 OCR", "整页 OCR") if s in methods) or "PDF 文本"


def parse_entries_from_lines(lines: Iterable[str], *, require_heading_prefix: bool = False) -> List[Tuple[int, str, int]]:
    """
    解析目录行。
    对 PDF 提取时“标题”和“页码”被拆成两行的情况，会尝试合并相邻行。
    """
    entries: List[Tuple[int, str, int]] = []
    buffer = ""

    def append_parsed(parsed: Tuple[int, str, int]) -> None:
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
            r"(?:第\s*[一二三四五六七八九十0-9]+\s*版)?\s*前\s*言|序\s*言|引\s*言|preface|foreword",
            normalize_line(title),
            re.IGNORECASE,
        )
    )


def is_appendix_parent_title(title: str) -> bool:
    return bool(re.fullmatch(r"附\s*录|appendix|appendices", normalize_line(title), re.IGNORECASE))


def is_appendix_child_title(title: str) -> bool:
    return bool(
        re.match(
            r"^(附\s*录\s*[A-Za-z0-9一二三四五六七八九十零〇]+|appendix\s+[A-Za-z0-9]+)",
            normalize_line(title),
            re.IGNORECASE,
        )
    )


def is_appendix_stop_title(title: str) -> bool:
    return bool(
        re.match(
            r"^(参考文献|索引|致谢|后记|跋|作者简介|主要符号表|常用符号|Contents|References|Bibliography|Index|Glossary|Acknowledg|Notes|Further\s+Reading|Suggested\s+Readings?)",
            normalize_line(title),
            re.IGNORECASE,
        )
    )


def numeric_heading_depth(title: str) -> Optional[int]:
    m = ARABIC_TITLE.match(clean_title(title))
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
    chinese_base = 0

    for level, title, page in entries:
        t = clean_title(title)

        ordinal = ordinal_level(t)
        if ordinal is not None:
            is_chinese_list = bool(re.match(rf"^(?:{CHINESE_NUM}[、.]|\({CHINESE_NUM}\)|\(\d+\))", t))
            level = min(6, ordinal + (chinese_base if is_chinese_list else 0))
        elif is_chapter_heading(t):
            chinese_base = 1
            level = 1
        elif re.match(rf"^第\s*(?:{CHINESE_NUM}|\d+)\s*节|^section\s+\d", t, re.I):
            level = infer_level(t)
            chinese_base = level
        elif re.match(r"^项目\s*\d+", t):
            chinese_base = 2
            level = 1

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
    for level, title, page in toc:
        if is_directory_title(title):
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
    """Require visible TOC rows on continuation pages; mere prose ending in numbers is insufficient."""
    cache: Dict[int, Tuple[bool, int]] = {}

    def evidence(pno: int) -> Tuple[bool, int]:
        if pno not in cache:
            page = doc[pno]
            text = page.get_text("text", sort=True).splitlines()
            heading = any(is_toc_heading_line(line) for line in text)
            dots = sum(bool(re.search(rf"[{LEADER_CHARS}]\s*[{LEADER_CHARS}][{LEADER_CHARS}\s]{{1,}}\s*{PAGE_TOKEN_RE}\b",
                                      normalize_line(line))) for line in text)
            # In leaderless tables the same right-aligned page column is set well
            # apart from the title. Running text rarely repeats that geometry.
            ends: List[int] = []
            for raw in text:
                match = re.search(rf"\S\s{{3,}}{PAGE_TOKEN_RE}\s*$", raw)
                if match and looks_like_toc_title(raw[:match.start() + 1]):
                    ends.append(match.end("page"))
            aligned = max((sum(abs(end - x) <= 2 for end in ends) for x in ends), default=0)
            cache[pno] = heading, max(dots, aligned if aligned >= 2 else 0)
        return cache[pno]

    scan_n = min(scan_first, len(doc))
    start = next((pno for pno in range(scan_n) if evidence(pno)[0]
                  and (evidence(pno)[1] or pno + 1 < len(doc) and evidence(pno + 1)[1] >= 2)), None)
    if start is None:
        scores = [evidence(pno)[1] for pno in range(scan_n)]
        if max(scores, default=0) < 2:
            raise ValueError("没有自动识别到目录页。请用 --toc-pages 手动指定，例如 --toc-pages 2-4。")
        start = scores.index(max(scores))
        while start > 0 and scores[start - 1] >= 2:
            start -= 1
    result = [start]
    for pno in range(start + 1, min(start + max_toc_pages, len(doc))):
        if not evidence(pno)[1]:
            break
        result.append(pno)
    return result


def is_toc_heading_line(line: str) -> bool:
    # A misplaced text glyph may follow the heading, e.g. "目 录 1".
    return bool(re.fullmatch(r"(?:目\s*录|(?:table\s+of\s+)?contents)(?:\s+\d+)?",
                             normalize_line(line), re.IGNORECASE))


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
        if any(is_toc_heading_line(line) for line in lines):
            candidates.append(pno)
            break

    if candidates:
        start = candidates[0]
        result: List[int] = []
        for pno in range(start, min(start + max_toc_pages, page_count)):
            if pno not in cache:
                cache[pno] = extract_lines_from_pages_ocr(doc, [pno], ocr_engine, toc_layout=toc_layout, scale=ocr_scale)
            parsed = parse_entries_from_lines(cache[pno])
            has_toc_word = any(is_toc_heading_line(line) for line in cache[pno])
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


@dataclass
class BookmarkRow:
    level: int
    title: str
    printed_page: Optional[int]
    pdf_page: Optional[int] = None
    origin_page: Optional[int] = None
    origin_point: Optional[Tuple[float, float]] = None


@dataclass
class BookmarkPreview:
    rows: List[BookmarkRow]
    toc_pages: List[int]
    page_offset: int
    page_count: int
    method: str
    source_stamp: Tuple[int, int]
    page_checks: List[TocPageCheck] = field(default_factory=list)


def _file_stamp(path: Path) -> Tuple[int, int]:
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


@dataclass
class LinkedPage:
    printed: int
    pdf: int
    roman: bool
    point: Optional[Tuple[float, float]]


def _linked_page_evidence(doc, toc_pages: Sequence[int]) -> List[LinkedPage]:
    pairs = []
    for pno in toc_pages:
        page = doc[pno]
        words = page.get_text("words")
        for link in page.get_links():
            if link["kind"] != pymupdf.LINK_GOTO or not 0 <= link.get("page", -1) < len(doc):
                continue
            rect = link["from"]
            inside = [w for w in words if rect.x0 <= (w[0]+w[2])/2 <= rect.x1
                      and rect.y0 <= (w[1]+w[3])/2 <= rect.y1]
            if not inside:
                continue
            token = normalize_line(max(inside, key=lambda w: w[2])[4])
            match = re.fullmatch(rf"[{LEADER_CHARS}\s]*{PAGE_TOKEN_RE}", token)
            if match:
                token = match["page"]
                printed = page_token_to_int(token)
                if printed is not None and printed > 0:
                    to = link.get("to")
                    point = (to.x, to.y) if isinstance(to, pymupdf.Point) else None
                    pairs.append(LinkedPage(printed, link["page"] + 1, not token.isdecimal(), point))
    return pairs


def _review_layout(doc, toc_pages: Sequence[int]) -> str:
    if not toc_pages:
        return "single"
    page = doc[toc_pages[0]]
    widths = [link["from"].width / page.rect.width for link in page.get_links()
              if link["kind"] == pymupdf.LINK_GOTO]
    if len(widths) >= 3 and median(widths) > 0.55:
        return "single"
    # Two printed page-number columns are stronger evidence than a gap between a title and its page.
    for pno in toc_pages[:2]:
        page = doc[pno]
        endings = []
        for line in page.get_text("blocks"):
            for span in str(line[4]).splitlines():
                if re.search(rf"[{LEADER_CHARS}]{{2,}}\s*{PAGE_TOKEN_RE}\s*$", span):
                    endings.append(line[2] / page.rect.width)
        if sum(.28 < x < .56 for x in endings) >= 2 and sum(.68 < x for x in endings) >= 2:
            return "double"
        words = page.get_text("words")
        numbers = [w for w in words if re.fullmatch(r"\d{1,4}", w[4])]
        left = [w for w in numbers if .30 < w[2] / page.rect.width < .55]
        right = [w for w in numbers if w[2] / page.rect.width > .70]
        if sum(any(abs(l[3] - r[3]) < max(3, l[3] - l[1]) for r in right) for l in left) >= 3:
            return "double"
    return "single"


def preview_bookmarks(
    input_pdf: Path, *, toc_pages_spec: Optional[str], page_offset: Optional[int],
    toc_layout: str, use_ocr: bool = True, ocr_scale: float = 3.0, scan_first: int = 20,
) -> BookmarkPreview:
    input_pdf = Path(input_pdf)
    stamp = _file_stamp(input_pdf)
    with pymupdf.open(input_pdf) as doc:
        engine = None
        cache = {}
        method = ""
        if toc_pages_spec:
            pages = parse_page_range(toc_pages_spec, len(doc))
        else:
            try:
                pages = auto_find_toc_pages(doc, scan_first=scan_first)
            except ValueError as exc:
                pages = []
                method = str(exc)
                if use_ocr:
                    try:
                        engine = load_ocr_engine()
                        pages, cache = auto_find_toc_pages_ocr(
                            doc, engine, toc_layout="single" if toc_layout == "auto" else toc_layout,
                            scan_first=scan_first, ocr_scale=ocr_scale,
                        )
                    except (ValueError, RuntimeError, ImportError, OSError) as ocr_error:
                        method = str(ocr_error)
        layout = _review_layout(doc, pages) if toc_layout == "auto" else toc_layout
        entries: List[TocEntry] = []
        page_checks: List[TocPageCheck] = []
        if pages:
            if toc_layout == "auto" and layout == "double":
                cache = {}
            entries, method = extract_review_entries(doc, pages, toc_layout=layout, use_ocr=use_ocr,
                                                     ocr_scale=ocr_scale, ocr_engine=engine, ocr_cache=cache,
                                                     page_checks=page_checks)
            entries = normalize_levels(nest_appendix_children(entries))

        pairs = _linked_page_evidence(doc, pages)
        votes = Counter(pair.pdf - pair.printed for pair in pairs if not pair.roman)
        default_offset = max(pages) + 1 if pages else 0
        if votes:
            delta, count = votes.most_common(1)[0]
            if count >= 2 and count > sum(votes.values()) / 2:
                default_offset = delta
        aligned = len(pairs) == len(entries) and all(
            printed == pair.printed for (_, _, printed), pair in zip(entries, pairs))
        rows = []
        for i, (level, title, printed) in enumerate(entries):
            # Roman front matter or a pagination reset can have a different offset.
            link = pairs[i] if aligned else None
            fixed = link.pdf if link and link.pdf != printed + default_offset else None
            rows.append(BookmarkRow(level, title, printed, fixed,
                                    link.pdf if link else None, link.point if link else None))
        return BookmarkPreview(rows, [p + 1 for p in pages], default_offset if page_offset is None else page_offset,
                               len(doc), method, stamp, page_checks)


def reviewed_toc(rows: Sequence[BookmarkRow], page_offset: int, page_count: int, *, keep_positions=False) -> List[list]:
    if not rows:
        raise ValueError("请至少添加一条书签。 / Add at least one bookmark.")
    result = []
    previous = 0
    for index, row in enumerate(rows, 1):
        title = row.title.strip()
        tag = f"第 {index} 行 / Row {index}"
        if not title:
            raise ValueError(f"{tag}：请填写标题。 / Enter a title.")
        if not 1 <= row.level <= 6 or row.level > previous + 1:
            raise ValueError(f"{tag}：首行须为 1 级，后续只能逐级深入（1–6）。 / Invalid bookmark level.")
        page = row.pdf_page
        if page is None:
            if row.printed_page is None or row.printed_page < 1:
                raise ValueError(f"{tag}：请填写正数页码或指定实际 PDF 页。 / Enter a page.")
            page = row.printed_page + page_offset
        if not 1 <= page <= page_count:
            raise ValueError(f"{tag}：实际 PDF 页 {page} 超出 1–{page_count}。 / Destination out of range.")
        item = [row.level, title, page]
        if keep_positions and row.origin_page == page and row.origin_point is not None:
            item.append({"kind": pymupdf.LINK_GOTO, "page": page - 1, "to": pymupdf.Point(*row.origin_point)})
        result.append(item)
        previous = row.level
    return result


def save_reviewed_bookmarks(input_pdf: Path, output_pdf: Path, toc: Sequence, *, expected_stamp=None) -> None:
    input_pdf, output_pdf = Path(input_pdf), Path(output_pdf)
    if expected_stamp is not None and _file_stamp(input_pdf) != expected_stamp:
        raise ValueError("校验期间源 PDF 已更改，请重新识别。 / The PDF changed. Run recognition again.")
    fd, temp_name = tempfile.mkstemp(prefix=".bookmarks-", suffix=".pdf", dir=output_pdf.parent)
    os.close(fd)
    try:
        with pymupdf.open(input_pdf) as doc:
            doc.set_toc(toc)
            doc.save(temp_name, garbage=4, deflate=True, encryption=pymupdf.PDF_ENCRYPT_KEEP)
        if expected_stamp is not None and _file_stamp(input_pdf) != expected_stamp:
            raise ValueError("保存期间源 PDF 已更改，请重新识别。 / The PDF changed. Run recognition again.")
        os.replace(temp_name, output_pdf)
    finally:
        Path(temp_name).unlink(missing_ok=True)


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
    preview = preview_bookmarks(input_pdf, toc_pages_spec=toc_pages_spec, page_offset=page_offset,
                                toc_layout=toc_layout, use_ocr=use_ocr, ocr_scale=ocr_scale, scan_first=scan_first)
    visible = []
    for row in preview.rows:
        target = row.pdf_page if row.pdf_page is not None else row.printed_page + preview.page_offset
        if not 1 <= target <= preview.page_count:
            print(f"[跳过] 页码越界：{row.title!r} -> {target}", file=sys.stderr)
        elif row.level <= max_level:
            visible.append((row.level, row.title, target))
    toc = normalize_levels(visible)
    if not toc:
        raise ValueError("没有解析出有效目录条目。请核对目录页和偏移量。")
    print(f"识别方式：{preview.method}")
    print("识别到的目录页 PDF 页码：", ", ".join(map(str, preview.toc_pages)))
    print(f"页码偏移量：{preview.page_offset}；识别到 {len(toc)} 条书签：")
    for level, title, page in toc:
        print(f"{'  ' * (level - 1)}- L{level} {title}  -> PDF第 {page} 页")
    if dry_run:
        print("\n--dry-run 已启用：没有写入 PDF。")
        return
    if append_existing:
        with pymupdf.open(input_pdf) as doc:
            toc = doc.get_toc(simple=False) + toc
    save_reviewed_bookmarks(input_pdf, output_pdf, toc, expected_stamp=preview.source_stamp)
    print(f"\n完成：写入 {len(toc)} 条书签。\n输出文件：{output_pdf}")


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
        help="实际 PDF 页 = 目录印刷页 + 偏移。省略时优先根据目录内链估算，否则使用目录末页的 PDF 页码。",
    )
    parser.add_argument(
        "--auto",
        action="store_true",
        help="自动查找目录页。也可用 --toc-pages 指定或修正范围。",
    )
    parser.add_argument(
        "--toc-layout",
        choices=("auto", "double", "single"),
        default="double",
        help="目录版式：auto=自动，double=左右双栏，single=单栏。命令行默认 double。",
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
        help="只使用文字层。默认对每张选中的目录页进行整页 OCR 核对。",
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
            stream.reconfigure(errors="replace")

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
    raise SystemExit(main())
