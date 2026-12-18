import unittest
from unittest.mock import patch

import pymupdf
from rapidocr_onnxruntime import RapidOCR

import add_pdf_bookmarks_from_toc as core


HEADINGS = (
    "1 Start Here", "2 Motor Setup", "3 Signal Test", "4 Source Data",
    "5 Control Loop", "6 Power Supply", "7 Review Results", "8 Speed Limits",
    "9 Load Table", "10 Cooling Notes",
)
NATIVE_INDICES = {0, 3, 6, 9}


def render_row(title, printed):
    with pymupdf.open() as strip:
        row = strip.new_page(width=440, height=32)
        row.insert_text((5, 22), title, fontsize=16)
        row.insert_text((400, 22), str(printed), fontsize=16)
        return row.get_pixmap(matrix=pymupdf.Matrix(3, 3)).tobytes("png")


def mixed_pdf(with_links, *, conflicting_title=False):
    first_printed = 11 if with_links else 1
    with pymupdf.open() as book:
        for _ in range(first_printed + len(HEADINGS) + 1):
            book.new_page(width=530, height=650)
        page = book[0]
        page.insert_text((54, 64), "Contents", fontsize=24)
        for i, title in enumerate(HEADINGS):
            y = 121 + i * 44
            printed = i + first_printed
            if i in NATIVE_INDICES:
                page.insert_text((55, y), title, fontsize=16)
                page.insert_text((450, y), str(printed), fontsize=16)
            if i not in NATIVE_INDICES or (conflicting_title and i == 3):
                line_box = pymupdf.Rect(50, y - 22, 490, y + 10)
                visible = "4 Energy Storage" if conflicting_title and i == 3 else title
                page.insert_image(line_box, stream=render_row(visible, printed))
            if with_links and i in (0, 6):
                page.insert_link({"kind": pymupdf.LINK_GOTO,
                                  "from": pymupdf.Rect(50, y - 17, 485, y + 5),
                                  "page": printed, "to": pymupdf.Point(60, 80)})
        return book.tobytes(deflate=True)


class MixedCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)

    def check_page(self, with_links):
        with pymupdf.open(stream=mixed_pdf(with_links), filetype="pdf") as doc:
            native, _ = core.extract_review_entries(doc, [0], toc_layout="single",
                                                     use_ocr=False, ocr_scale=2)
            self.assertEqual([row[1] for row in native], [HEADINGS[i] for i in sorted(NATIVE_INDICES)])

            checks = []
            rows, _ = core.extract_review_entries(doc, [0], toc_layout="single",
                                                 use_ocr=True, ocr_scale=2,
                                                 ocr_engine=self.ocr, page_checks=checks)
        first_printed = 11 if with_links else 1
        self.assertEqual(rows, [(1, title, i + first_printed) for i, title in enumerate(HEADINGS)])
        self.assertEqual(len(checks), 1)
        self.assertEqual((checks[0].page, checks[0].native_count, checks[0].added), (1, 4, 6))
        self.assertGreaterEqual(checks[0].ocr_count, 6)

    def test_image_only_rows_interleaved_with_unlinked_text(self):
        self.check_page(with_links=False)

    def test_image_only_rows_interleaved_with_partially_linked_text(self):
        self.check_page(with_links=True)

    def test_disputed_native_title_is_preserved_and_flagged(self):
        with pymupdf.open(stream=mixed_pdf(True, conflicting_title=True), filetype="pdf") as doc:
            checks = []
            rows, _ = core.extract_review_entries(doc, [0], toc_layout="single",
                                                 use_ocr=True, ocr_scale=2,
                                                 ocr_engine=self.ocr, page_checks=checks)
        self.assertEqual([row[1] for row in rows], list(HEADINGS))
        self.assertIn("title_conflict", checks[0].issues)


class CoverageWarningTests(unittest.TestCase):
    def test_unavailable_and_disabled_ocr_preserve_native_rows_and_mark_each_page(self):
        native = [(1, HEADINGS[i], i + 1) for i in sorted(NATIVE_INDICES)]
        with pymupdf.open(stream=mixed_pdf(False), filetype="pdf") as doc:
            doc.select([0, 0])
            for enabled, issue in [(True, "ocr_unavailable"), (False, "unchecked")]:
                checks = []
                with self.subTest(enabled=enabled), patch.object(
                    core, "load_ocr_engine", side_effect=RuntimeError("OCR offline")
                ) as loader:
                    rows, _ = core.extract_review_entries(doc, [0, 1], toc_layout="single",
                                                         use_ocr=enabled, ocr_scale=2, page_checks=checks)
                    self.assertEqual(rows, native * 2)
                    self.assertEqual([check.page for check in checks], [1, 2])
                    for check in checks:
                        self.assertEqual((check.native_count, check.ocr_count, check.added), (4, None, 0))
                        self.assertIn(issue, check.issues)
                    self.assertEqual(loader.call_count, int(enabled))

    def test_equal_counts_can_hide_different_missing_rows(self):
        first, second, third, last = [(1, HEADINGS[i], i + 1) for i in range(4)]
        rows, added, issues = core.merge_toc_rows([first, second, last], [first, third, last])
        self.assertEqual(rows, [first, second, third, last])
        self.assertEqual(added, 1)
        self.assertIn("unmatched_native", issues)

    def test_repeated_identical_rows_are_matched_per_occurrence(self):
        duplicate = (2, "2.1 Shared heading", 5)
        last = (1, "3 Next", 6)
        single, repeated = [duplicate, last], [duplicate, duplicate, last]
        self.assertEqual(core.merge_toc_rows(single, repeated)[:2], (repeated, 1))
        self.assertEqual(core.merge_toc_rows(repeated, single)[:2], (repeated, 0))

    def test_different_pages_for_the_same_title_are_flagged(self):
        native = [(1, "2 Results", 15)]
        rows, added, issues = core.merge_toc_rows(native, [(1, "2 Results", 5)])
        self.assertEqual((rows, added), (native, 0))
        self.assertIn("page_conflict", issues)


if __name__ == "__main__":
    unittest.main()
