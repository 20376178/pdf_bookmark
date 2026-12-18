import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf

import add_pdf_bookmarks_from_toc as core


class BookmarkReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / "source.pdf"
        self.output = self.root / "reviewed.pdf"

    def make_book(self, *, with_contents=False):
        with pymupdf.open() as doc:
            for _ in range(8):
                doc.new_page()
            if with_contents:
                toc = doc[0]
                toc.insert_text((60, 50), "Contents", fontsize=18)
                entries = [
                    ("Preface", "ii", 3),
                    ("1 Overview", "1", 5),
                    ("2 Results", "2", 6),
                ]
                for i, (title, printed, actual) in enumerate(entries):
                    y = 100 + i * 30
                    toc.insert_text((65, y), title)
                    toc.insert_text((245, y), "...................................")
                    toc.insert_text((405, y), printed)
                    toc.insert_link({
                        "kind": pymupdf.LINK_GOTO,
                        "from": pymupdf.Rect(60, y - 15, 430, y + 5),
                        "page": actual - 1,
                        "to": pymupdf.Point(72, y),
                    })
            doc.set_toc([[1, "Original", 1]])
            doc.save(self.source)

    def preview(self, toc_pages=None, offset=None):
        return core.preview_bookmarks(self.source, toc_pages_spec=toc_pages, page_offset=offset,
                                      toc_layout="single", use_ocr=False)

    def test_preview_leaves_source_and_original_outline_intact(self):
        self.make_book(with_contents=True)
        before = self.source.read_bytes()
        preview = self.preview("1")
        self.assertEqual(preview.toc_pages, [1])
        self.assertEqual(len(preview.rows), 3)
        self.assertFalse(self.output.exists())
        self.assertEqual(self.source.read_bytes(), before)
        with pymupdf.open(self.source) as doc:
            self.assertEqual(doc.get_toc(), [[1, "Original", 1]])

    def test_roman_front_matter_and_arabic_body_use_separate_offsets(self):
        self.make_book(with_contents=True)
        preview = self.preview("1")
        self.assertEqual(preview.page_offset, 4)
        self.assertEqual([row.printed_page for row in preview.rows], [2, 1, 2])
        self.assertEqual([row.pdf_page for row in preview.rows], [3, None, None])
        for offset, pages in [(4, [3, 5, 6]), (5, [3, 6, 7])]:
            with self.subTest(offset=offset):
                toc = core.reviewed_toc(preview.rows, offset, preview.page_count)
                self.assertEqual([item[2] for item in toc], pages)

    def test_empty_preview_can_be_filled_in_manually(self):
        self.make_book()
        preview = self.preview()
        self.assertEqual(preview.rows, [])
        preview.rows.append(core.BookmarkRow(1, "Start", 2))
        toc = core.reviewed_toc(preview.rows, -1, preview.page_count)
        core.save_reviewed_bookmarks(self.source, self.output, toc, expected_stamp=preview.source_stamp)
        with pymupdf.open(self.output) as saved:
            self.assertEqual(saved.get_toc(), [[1, "Start", 1]])
        with pymupdf.open(self.source) as original:
            self.assertEqual(original.get_toc(), [[1, "Original", 1]])

    def test_save_in_place_replaces_only_the_outline(self):
        self.make_book()
        preview = self.preview()
        toc = [[1, "Reviewed", 5], [2, "Details", 5]]
        core.save_reviewed_bookmarks(self.source, self.source, toc, expected_stamp=preview.source_stamp)
        with pymupdf.open(self.source) as saved:
            self.assertEqual(len(saved), 8)
            self.assertEqual(saved.get_toc(), toc)
        self.assertEqual(set(self.root.iterdir()), {self.source})

    def test_failed_replace_preserves_input_and_existing_output(self):
        self.make_book()
        self.output.write_bytes(self.source.read_bytes())
        preview = self.preview()
        original_files = {p: p.read_bytes() for p in self.root.iterdir()}
        for target in [self.source, self.output]:
            with self.subTest(target=target.name):
                with patch.object(core.os, "replace", side_effect=PermissionError("file in use")):
                    with self.assertRaises(PermissionError):
                        core.save_reviewed_bookmarks(self.source, target, [[1, "Changed", 3]],
                                                     expected_stamp=preview.source_stamp)
                self.assertEqual({p: p.read_bytes() for p in self.root.iterdir()}, original_files)

    def test_change_to_source_since_preview_prevents_new_output(self):
        self.make_book()
        preview = self.preview()
        with self.source.open("ab") as pdf:
            pdf.write(b"\n% changed during review\n")
        changed_data = self.source.read_bytes()
        with self.assertRaises(ValueError):
            core.save_reviewed_bookmarks(self.source, self.output, [[1, "Start", 1]],
                                         expected_stamp=preview.source_stamp)
        self.assertEqual(self.source.read_bytes(), changed_data)
        self.assertEqual(set(self.root.iterdir()), {self.source})

    def test_distinct_same_page_link_positions_survive_save(self):
        self.make_book()
        rows = [core.BookmarkRow(1, "Same heading", 1, origin_page=5, origin_point=(60, y))
                for y in (100, 275)]
        toc = core.reviewed_toc(rows, 4, 8, keep_positions=True)
        core.save_reviewed_bookmarks(self.source, self.output, toc)
        with pymupdf.open(self.output) as doc:
            actual = doc.get_toc(simple=False)
        self.assertEqual([item[:3] for item in actual], [[1, "Same heading", 5]] * 2)
        self.assertEqual([tuple(item[3]["to"]) for item in actual], [(60, 100), (60, 275)])

    def test_moving_destination_discards_original_coordinates(self):
        row = core.BookmarkRow(1, "Methods", 1, origin_page=5, origin_point=(105, 275))
        self.assertEqual(len(core.reviewed_toc([row], 4, 8, keep_positions=True)[0]), 4)
        self.assertEqual(core.reviewed_toc([row], 5, 8, keep_positions=True), [[1, "Methods", 6]])
        row.pdf_page = 3
        self.assertEqual(core.reviewed_toc([row], 4, 8, keep_positions=True), [[1, "Methods", 3]])

    def test_invalid_destinations_and_hierarchy_require_correction(self):
        root = core.BookmarkRow(1, "Start", 1)
        invalid = [
            [],
            [core.BookmarkRow(1, "Missing page", None)],
            [core.BookmarkRow(1, "Before start", 0)],
            [core.BookmarkRow(1, "After end", 9)],
            [core.BookmarkRow(1, "Fixed page out of bounds", None, 9)],
            [core.BookmarkRow(1, "  ", 1)],
            [core.BookmarkRow(2, "Orphan", 1)],
            [root, core.BookmarkRow(3, "Skipped parent", 2)],
            [root, core.BookmarkRow(0, "Invalid level", 2)],
        ]
        for rows in invalid:
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                core.reviewed_toc(rows, 0, 8)


if __name__ == "__main__":
    unittest.main()
