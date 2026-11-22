import unittest

from PyQt6.QtCore import QLineF, QRectF

from board_app.snapping import snap


class SnappingTests(unittest.TestCase):
    def test_shift_keeps_exact_alignment_guide(self):
        from board_app.snapping import SnapIndex
        result = SnapIndex([QRectF(0, 0, 100, 100)]).snap(
            QRectF(200, 0, 40, 60), 1, False, True, locked_axis=1)
        self.assertEqual(result.dy, 0)
        self.assertIn(QLineF(0, 0, 240, 0), result.guides)

    def test_grid_changes_near_requested_zoom_levels(self):
        from board_app.snapping import visible_grid_step
        self.assertEqual([visible_grid_step(z) for z in (.125, .8, .85, .97, .98, 1, 2.2, 3.2, 4.3, 8)],
                         [320, 80, 80, 80, 20, 20, 20, 20, 5, 5])

    def test_grid(self):
        moving = QRectF(18, 43, 13, 11)
        result = snap(moving, [], 1, grid=True, objects=False)
        self.assertEqual((result.dx, result.dy), (2, -3))
        result = snap(moving, [], 1, grid=True, objects=False, grid_step=10)
        self.assertEqual((result.dx, result.dy), (2, -3))
        result = snap(moving, [], 1, grid=True, objects=False, grid_step=16)
        self.assertEqual((result.dx, result.dy), (-2, 5))
        result = snap(moving, [QRectF(17, 42, 13, 11)], 1, grid=False, objects=False)
        self.assertEqual((result.dx, result.dy, result.guides), (0, 0, []))

    def test_edges_and_centers(self):
        result = snap(QRectF(24, 5, 10, 45), [QRectF(0, 0, 25, 30)], 1, False, True)
        self.assertEqual((result.dx, result.dy), (1, -5))
        self.assertIn(QLineF(25, 0, 25, 45), result.guides)

        result = snap(QRectF(4, 45, 32, 10), [QRectF(0, 0, 40, 39)], 1, False, True)
        self.assertEqual(result.dy, -6)

        result = snap(QRectF(6, 10, 32, 20), [QRectF(0, 0, 40, 40)], 1, False, True)
        self.assertEqual((result.dx, result.dy), (-2, 0))
        self.assertIn(QLineF(0, 20, 40, 20), result.guides)

    def test_equal_gaps(self):
        for axis in ("x", "y"):
            for moving_start, correction in ((29, 1), (119, 1), (-62, 2)):
                with self.subTest(axis=axis, moving_start=moving_start):
                    def rect(start):
                        if axis == "x":
                            return QRectF(start, 0, 10, 10)
                        return QRectF(0, start, 10, 10)

                    result = snap(rect(moving_start), [rect(0), rect(60)], 1, False, True)
                    self.assertEqual(getattr(result, f"d{axis}"), correction)
                    gaps = [
                        guide
                        for guide in result.guides
                        if (guide.y1() == guide.y2() == 5 if axis == "x"
                            else guide.x1() == guide.x2() == 5)
                    ]
                    endpoints = {29: [(10, 30), (40, 60)], 119: [(10, 60), (70, 120)],
                                 -62: [(-50, 0), (10, 60)]}[moving_start]
                    expected = [QLineF(a, 5, b, 5) if axis == "x" else QLineF(5, a, 5, b)
                                for a, b in endpoints]
                    self.assertEqual(gaps, expected)

    def test_equal_gaps_rejects_overlapping_pairs(self):
        moving = QRectF(20, 0, 13, 10)
        neighbors = [QRectF(0, 0, 30, 10), QRectF(12, 0, 25, 10)]
        result = snap(moving, neighbors, 5, False, True)
        self.assertEqual(result.dx, 0)

    def test_orthogonal_overlap(self):
        moving = QRectF(29, 5, 10, 100)
        neighbors = [QRectF(0, 0, 10, 10), QRectF(60, 100, 10, 10)]
        result = snap(moving, neighbors, 1, False, True)
        self.assertEqual(result.dx, 0)
        result = snap(QRectF(9, 90, 10, 10), [QRectF(0, 0, 10, 10)], 1, False, True)
        self.assertEqual((result.dx, result.dy), (1, 0))

    def test_separated_objects_align_edges_and_centers(self):
        result = snap(QRectF(200, 3, 40, 60), [QRectF(0, 0, 100, 100)], 1, False, True)
        self.assertEqual(result.dy, -3)
        self.assertIn(QLineF(0, 0, 240, 0), result.guides)
        result = snap(QRectF(200, 22, 40, 60), [QRectF(0, 0, 100, 100)], 1, False, True)
        self.assertEqual(result.dy, -2)
        self.assertIn(QLineF(0, 50, 240, 50), result.guides)

    def test_index_matches_reference_across_drag(self):
        from board_app.snapping import SnapIndex

        bounds = QRectF(0, 0, 9, 12)
        neighbors = [QRectF(i * 7, i % 4 * 3, 3 + i % 5, 8) for i in range(14)]
        index = SnapIndex(list(reversed(neighbors)))
        for x in range(-20, 120, 3):
            moving = bounds.translated(x, x % 23 - 6)
            self.assertEqual(index.snap(moving, 1.3, True, True),
                             snap(moving, neighbors, 1.3, True, True))

    def test_screen_tolerance(self):
        moving = QRectF(3, 4, 5, 5)
        result = snap(moving, [], 2, True, False)
        self.assertEqual((result.dx, result.dy), (-3, -4))
        result = snap(moving, [], 3, True, False)
        self.assertEqual((result.dx, result.dy), (0, 0))
        result = snap(QRectF(8, 10, 5, 5), [], 0.5, True, False)
        self.assertEqual((result.dx, result.dy), (-8, -10))

    def test_group_bounds(self):
        left = QRectF(13, 60, 10, 10)
        right = QRectF(38, 62, 9, 11)
        group = left.united(right)
        result = snap(group, [QRectF(49, 65, 15, 30)], 1, False, True)
        self.assertEqual((result.dx, result.dy), (2, 5))

    def test_tie_prefers_object(self):
        moving = QRectF(22, 0, 7, 10)
        neighbor = QRectF(31, 2, 20, 15)
        result = snap(moving, [neighbor], 1, True, True, grid_step=20)
        self.assertEqual(result.dx, 2)
        result = snap(moving, [neighbor.translated(1, 0)], 1, True, True, grid_step=20)
        self.assertEqual(result.dx, -2)

    def test_input_order_does_not_change_tie(self):
        moving = QRectF(18, 0, 7, 10)
        neighbors = [QRectF(0, -10, 16, 14), QRectF(27, 6, 20, 10)]
        first = snap(moving, neighbors, 1, False, True)
        second = snap(moving, list(reversed(neighbors)), 1, False, True)
        self.assertEqual(first.dx, -2)
        self.assertEqual(first, second)

    def test_resize_equal_spacing_changes_only_active_edge(self):
        from board_app.snapping import SnapIndex
        neighbors = [QRectF(100, -100, 10, 400), QRectF(200, -100, 10, 400)]
        result = SnapIndex(neighbors).snap_resize(QRectF(-200, 0, 207, 100),
                                                 (1, 1), 1, False, True, 40)
        self.assertAlmostEqual(result.dx, 3)
        self.assertAlmostEqual(result.dy, 300 / 207)
        self.assertEqual(len(result.guides), 2)
