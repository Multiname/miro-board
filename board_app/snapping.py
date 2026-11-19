from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import chain, combinations, product
from math import isfinite, ulp

from PyQt6.QtCore import QLineF, QRectF


SCREEN_TOLERANCE = 8


@dataclass
class SnapResult:
    """Scene translation and the guide segments for the winning candidates."""

    dx: float
    dy: float
    guides: list[QLineF]


@dataclass(frozen=True, order=True)
class _Span:
    start: float
    end: float

    @property
    def center(self) -> float:
        return (self.start + self.end) / 2

    def overlap(self, other: "_Span") -> "_Span":
        return _Span(max(self.start, other.start), min(self.end, other.end))


@dataclass(frozen=True, order=True)
class _Projection:
    along: _Span
    across: _Span


@dataclass(frozen=True)
class _Candidate:
    delta: float
    priority: int
    segments: tuple[tuple[float, float, float, float], ...] = ()
    alignment: tuple[float, _Span] | None = None

    def guides(self, moving_across: _Span, across_delta: float, horizontal: bool) -> list[QLineF]:
        segments = self.segments
        if self.alignment is not None:
            target, neighbor = self.alignment
            start = min(moving_across.start + across_delta, neighbor.start)
            end = max(moving_across.end + across_delta, neighbor.end)
            segments = ((target, start, target, end),)
        if horizontal:
            return [QLineF(*segment) for segment in segments]
        return [QLineF(y1, x1, y2, x2) for x1, y1, x2, y2 in segments]


def _project(rect: QRectF, horizontal: bool) -> _Projection:
    x = _Span(rect.left(), rect.right())
    y = _Span(rect.top(), rect.bottom())
    return _Projection(x, y) if horizontal else _Projection(y, x)


def _object_candidates(
    moving: _Projection, neighbors: list[_Projection], pair_index=None, tolerance=0.0
) -> Iterator[_Candidate]:
    relevant = []
    for neighbor in neighbors:
        across = moving.across.overlap(neighbor.across)
        if across.end <= across.start:
            continue
        relevant.append(neighbor)
        edges = product(
            (moving.along.start, moving.along.end),
            (neighbor.along.start, neighbor.along.end),
        )
        for source, target in edges:
            yield _Candidate(target - source, 0, alignment=(target, neighbor.across))
        target = neighbor.along.center
        yield _Candidate(target - moving.along.center, 0, alignment=(target, neighbor.across))

    width = moving.along.end - moving.along.start
    pairs = (combinations(sorted(relevant), 2) if pair_index is None
             else pair_index.pairs(moving, relevant, tolerance))
    for first, second in pairs:
        left, right = first.along, second.along
        across = moving.across.overlap(first.across).overlap(second.across)
        gap = right.start - left.end
        if gap <= 0 or across.end <= across.start:
            continue
        baseline = across.center
        before = left.start - gap
        after = right.end + gap
        yield _Candidate(
            before - width - moving.along.start,
            1,
            ((before, baseline, left.start, baseline), (left.end, baseline, right.start, baseline)),
        )
        yield _Candidate(
            after - moving.along.start,
            1,
            ((left.end, baseline, right.start, baseline), (right.end, baseline, after, baseline)),
        )
        if gap > width:
            middle = left.end + (gap - width) / 2
            yield _Candidate(
                middle - moving.along.start,
                1,
                ((left.end, baseline, middle, baseline),
                 (middle + width, baseline, right.start, baseline)),
            )


def _choose(
    moving: _Projection,
    neighbors: list[_Projection],
    tolerance: float,
    grid_step: float | None,
    pair_index=None,
) -> _Candidate:
    candidates = _object_candidates(moving, neighbors, pair_index, tolerance)
    if grid_step is not None:
        start = moving.along.start
        grid_delta = round(start / grid_step) * grid_step - start
        candidates = chain((_Candidate(grid_delta, 2),), candidates)
    return min(
        (candidate for candidate in candidates if abs(candidate.delta) <= tolerance),
        key=lambda candidate: (
            abs(candidate.delta),
            candidate.priority,
            candidate.delta,
            candidate.alignment or (),
            candidate.segments,
        ),
        default=_Candidate(0, 2),
    )


class _AxisIndex:
    """Find right neighbors that can produce a gap target inside tolerance."""

    def __init__(self, neighbors):
        self.neighbors = neighbors
        self.by_start = sorted(neighbors, key=lambda n: n.along.start)
        self.starts = [n.along.start for n in self.by_start]
        self.by_sum = sorted(neighbors, key=lambda n: n.along.start + n.along.end)
        self.sums = [n.along.start + n.along.end for n in self.by_sum]

    def pairs(self, moving, relevant, tolerance):
        start = moving.along.start
        width = moving.along.end - start
        for left in relevant:
            # Solve each of the three equal-gap equations for the right
            # neighbor's start (before/middle), or its start + end (after).
            before = left.along.start + left.along.end - width - start
            middle = 2 * start - left.along.end + width
            after = start + left.along.end
            for keys, neighbors, target, radius in (
                (self.starts, self.by_start, before, tolerance),
                (self.starts, self.by_start, middle, 2 * tolerance),
                (self.sums, self.by_sum, after, tolerance),
            ):
                # Widen only the search bounds for floating-point reassociation.
                # The original candidate check still enforces exact tolerance.
                padding = 8 * ulp(max(abs(start), abs(left.along.start),
                                      abs(left.along.end), width, abs(target), radius, 1))
                low = bisect_left(keys, target - radius - padding)
                high = bisect_right(keys, target + radius + padding)
                for right in neighbors[low:high]:
                    if right.along.start > left.along.end:
                        yield left, right


class SnapIndex:
    """Per-gesture sorted neighbor projections, shared by successive moves."""

    def __init__(self, neighbors):
        self.axes = [_AxisIndex([_project(rect.normalized(), horizontal) for rect in neighbors])
                     for horizontal in (True, False)]

    def snap(self, moving, scale, grid, objects, grid_step=20):
        return _snap_axes(moving, scale, grid, grid_step,
                          [(index.neighbors if objects else [], index) for index in self.axes])


def _snap_axes(moving, scale, grid, grid_step, neighbors_by_axis):
    if not isfinite(scale) or scale <= 0:
        return SnapResult(0, 0, [])
    step = grid_step if grid and isfinite(grid_step) and grid_step > 0 else None
    bounds = moving.normalized()
    axes = [_project(bounds, horizontal) for horizontal in (True, False)]
    x, y = [_choose(axis, neighbors, SCREEN_TOLERANCE / scale, step, index)
            for axis, (neighbors, index) in zip(axes, neighbors_by_axis)]
    guides = x.guides(axes[0].across, y.delta, True) + y.guides(axes[1].across, x.delta, False)
    return SnapResult(x.delta, y.delta, guides)


def snap(
    moving: QRectF,
    neighbors: list[QRectF],
    scale: float,
    grid: bool,
    objects: bool,
    grid_step: float = 20,
) -> SnapResult:
    """Snap a scene bounding rectangle, using a positive scene-to-screen zoom factor.

    Pass the union of the selected objects for a group drag and omit them from
    neighbors. Grid snapping uses the top-left corner of the moving bounds.
    """
    others = [neighbor.normalized() for neighbor in neighbors] if objects else []
    projections = [([_project(other, horizontal) for other in others], None)
                   for horizontal in (True, False)]
    return _snap_axes(moving, scale, grid, grid_step, projections)
