"""Regression checks for frame timing and memory ownership in delivery QA."""
from pathlib import Path
import sys
import unittest
import weakref
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble_edit
import verify_master_mp4 as qa


class FrameClockTests(unittest.TestCase):
    def test_nonzero_origin_and_quantized_grid(self):
        pts = [501 + round(i * 1000 / 60) for i in range(300)]
        self.assertTrue(assemble_edit.check_frame_clock(pts, "1/1000", 60)["confirmed"])

    def test_displaced_frame_with_same_total_duration(self):
        pts = [256 * i for i in range(300)]
        pts[120] -= 150
        result = assemble_edit.check_frame_clock(pts, "1/15360", 60)
        self.assertFalse(result["confirmed"])
        self.assertEqual(result["frame"], 120)

    def test_missing_duplicate_and_single_frame(self):
        for pts in ([0, None], [0, 0]):
            self.assertIsNotNone(assemble_edit.check_frame_clock(pts, "1/60", 60)["error"])
        single = assemble_edit.check_frame_clock([50], "1/60", 60)
        self.assertIsNone(single["error"])
        self.assertFalse(single["confirmed"])


class CutBatchTests(unittest.TestCase):
    def test_batch_reports_own_no_pixel_buffers(self):
        buffers = []

        def decode(ffmpeg, mp4, indices, width, height):
            pixels = np.zeros((len(indices), height, width, 3), dtype=np.uint8)
            pixels[1] = 255
            buffers.append(weakref.ref(pixels))
            return dict(zip(indices, pixels))

        rows = [None, None]
        reasons = []
        with patch.object(qa, "_decode_exact_frames_rgb", side_effect=decode):
            for i in range(2):
                batch = [dict(label="jump", position=i, idx_a=10, idx_b=11, max_mad=6,
                              roi_raw=[1, 1, 4, 4], roi_box=(1, 1, 5, 5))]
                decoded = qa._evaluate_cut_batch("ffmpeg", Path("test.mp4"), batch, 8, 8, rows, reasons)
                self.assertEqual(decoded, 2)
                self.assertIsNone(buffers[-1]())
        self.assertEqual(len(reasons), 2)
        self.assertTrue(all(row["mad"] == 255 and not row["passed"] for row in rows))


if __name__ == "__main__":
    unittest.main()
