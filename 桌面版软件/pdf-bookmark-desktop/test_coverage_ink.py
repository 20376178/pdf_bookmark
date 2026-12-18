import unittest
from unittest.mock import Mock

import pymupdf

import add_pdf_bookmarks_from_toc as core


def draw_image_row(page, baseline, title, printed):
    with pymupdf.open() as strip:
        line = strip.new_page(width=465, height=30)
        line.insert_text((25, 20), title, fontsize=16)
        line.insert_text((420, 20), str(printed), fontsize=16)
        image = line.get_pixmap(matrix=pymupdf.Matrix(2, 2)).tobytes("png")
    page.insert_image(pymupdf.Rect(20, baseline - 20, 485, baseline + 10), stream=image)


class PageInkCoverageTests(unittest.TestCase):
    def check_page(self, *, missing_row):
        native = [(1, "1 Motor Setup", 11), (1, "3 Supply Voltage", 13), (1, "4 Test Results", 14)]
        with pymupdf.open() as book:
            page = book.new_page(width=515, height=650)
            detections = []
            for (_, title, printed), baseline in zip(native, (154, 246, 292)):
                page.insert_text((45, baseline), title, fontsize=16)
                page.insert_text((440, baseline), str(printed), fontsize=16)
                top, bottom = baseline - 15, baseline + 2
                box = [(45, top), (460, top), (460, bottom), (45, bottom)]
                detections.append((box, f"{title} {printed}", 1.0))
            if missing_row:
                draw_image_row(page, 200, "2 Signal Test", 12)
            page.draw_line((35, 270), (470, 270), width=2)
            draw_image_row(page, 633, "Reference Manual", 99)

            # Reproduce a whole-line OCR omission while rendering the actual PDF for the ink check.
            ocr = Mock(return_value=(detections, 0))
            ocr.text_recognizer.return_value = ([], 0)
            checks = []
            entries, _ = core.extract_review_entries(book, [0], toc_layout="single", use_ocr=True,
                                                     ocr_scale=1, ocr_engine=ocr, page_checks=checks)
        ocr.assert_called_once()
        self.assertEqual(entries, native)
        (check,) = checks
        self.assertEqual((check.page, check.native_count, check.ocr_count, check.added), (1, 3, 3, 0))
        return check

    def test_image_row_missing_from_both_text_and_ocr_is_flagged(self):
        self.assertIn("unreadable_rows", self.check_page(missing_row=True).issues)

    def test_horizontal_rule_and_raster_footer_do_not_trigger_a_missing_row(self):
        self.assertNotIn("unreadable_rows", self.check_page(missing_row=False).issues)


if __name__ == "__main__":
    unittest.main()
