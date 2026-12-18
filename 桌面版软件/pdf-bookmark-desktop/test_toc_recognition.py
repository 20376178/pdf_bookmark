import os
import unittest
from unittest.mock import patch

import add_pdf_bookmarks_from_toc as toc


class RecognitionTests(unittest.TestCase):
    def test_numbered_levels(self):
        entries = [
            (1, "1 First", 1), (1, "1.1 Overview", 2), (1, "1.1.1细节", 3),
            (1, "Introduction", 4), (1, "第十章 工具", 5), (1, "第一节 初步", 6),
            (1, "一、结构", 7), (1, "（一）准备", 8),
            (1, "Ⅲ. Results", 9), (1, "Section 3.1.2 Results", 10),
        ]
        self.assertEqual([r[0] for r in toc.apply_structural_heading_levels(entries)],
                         [1, 2, 3, 1, 1, 2, 3, 4, 1, 3])
        self.assertEqual(toc.page_token_to_int("ⅻ"), 12)
        self.assertIsNone(toc.page_token_to_int("IIV"))
        self.assertIsNone(toc.ordinal_level("mix and match"))
        self.assertIsNone(toc.parse_toc_line("3.14 ........ 15"))
        self.assertIsNone(toc.parse_toc_line("•••••• ........ 15"))
        self.assertEqual(toc.parse_toc_line("Chapter 2 ISO 9001 ...... 1")[1], "Chapter 2 ISO 9001")

    def test_auto_rejects_prose_mention_and_body_numbers(self):
        with toc.pymupdf.open() as doc:
            for _ in range(5):
                doc.new_page()
            doc[0].insert_text((45, 70), "An introduction to the contents of the manual.")
            doc[1].insert_text((50, 60), "Table of Contents")
            doc[1].insert_text((50, 100), "1 Introduction ......... 1")
            doc[1].insert_text((50, 125), "1.1 Start ......... 2")
            doc[2].insert_text((50, 110), "2 A longer title ......... 3")
            doc[3].insert_text((50, 90), "1 In this study the reading was 1024")
            doc[3].insert_text((50, 115), "2 The measurements began in 2024")
            doc[3].insert_text((50, 140), "See the table of contents for support.")
            self.assertEqual(toc.auto_find_toc_pages(doc), [1, 2])

    def test_two_columns_keep_reading_order(self):
        with toc.pymupdf.open() as doc:
            page = doc.new_page(width=600, height=700)
            for x, y, title, printed in [(30, 95, "1 First", 1), (40, 125, "1.1 Child", 2),
                                         (330, 95, "2 Next", 3), (340, 125, "2.1 Appendix", 4)]:
                page.insert_text((x, y), title)
                page.insert_text((x + 95, y), "........................")
                page.insert_text((x + 190, y), str(printed))
            rows, _ = toc.extract_review_entries(doc, [0], toc_layout="double", use_ocr=False, ocr_scale=3)
            self.assertEqual(rows, [(1, "1 First", 1), (2, "1.1 Child", 2),
                                    (1, "2 Next", 3), (2, "2.1 Appendix", 4)])

    def test_plain_linked_rows_and_footer(self):
        with toc.pymupdf.open() as doc:
            for _ in range(4):
                doc.new_page()
            page = doc[0]
            for i, title in enumerate(("1 First", "1.1 Second")):
                y = 100 + i * 19
                page.insert_text((52, y), title)
                page.insert_text((280, y), str(i + 1))
                page.insert_link({"kind": toc.pymupdf.LINK_GOTO, "from": toc.pymupdf.Rect(50, y - 13, 290, y + 3),
                                  "page": i + 1})
            page.insert_text((50, page.rect.height - 10), "Reports 2025")
            rows, method = toc.extract_review_entries(doc, [0], toc_layout="single", use_ocr=True, ocr_scale=3)
            self.assertEqual((rows, method), ([(1, "1 First", 1), (2, "1.1 Second", 2)], "PDF 文本"))

    def test_scan_uses_cached_ocr(self):
        with toc.pymupdf.open() as doc, patch.object(toc, "load_ocr_engine", side_effect=AssertionError):
            doc.new_page()
            rows, method = toc.extract_review_entries(doc, [0], toc_layout="single", use_ocr=True, ocr_scale=3,
                ocr_cache={0: ["1 Overview ........ 1", "1.1 Examples ........ 3"]})
            self.assertEqual(rows, [(1, "1 Overview", 1), (2, "1.1 Examples", 3)])
            self.assertIn("整页 OCR", method)

    @unittest.skipUnless(os.environ.get("BOOKMARK_TOC_SAMPLE"), "local sample not supplied")
    def test_real_mixed_toc(self):
        with toc.pymupdf.open(os.environ["BOOKMARK_TOC_SAMPLE"]) as doc:
            pages = toc.auto_find_toc_pages(doc)
            self.assertEqual(pages, [8, 9])
            rows, _ = toc.extract_review_entries(doc, pages, toc_layout="single", use_ocr=True, ocr_scale=3)
            self.assertEqual(len(rows), 43)
            targets = [link["page"] + 1 for pno in pages for link in doc[pno].get_links()]
            self.assertEqual([row[2] + 10 for row in rows], targets)
            self.assertEqual(rows[26], rows[27])
            self.assertIn("MT1050 C0", rows[11][1])
            self.assertIn("Analog IO", rows[32][1])
            self.assertIn("Digital IO", rows[33][1])


if __name__ == "__main__":
    unittest.main()
