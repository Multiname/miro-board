from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from itertools import chain, combinations, product
from math import isfinite, ulp

from PyQt6.QtCore import QLineF, QRectF


SCREEN_TOLERANCE = 8
GRID_SUBDIVISIONS = 4


def visible_grid_layers(scale: float) -> tuple[tuple[float, int], ...]:
    """Return visible (scene step, contrast) pairs, from coarsest to finest."""
    if not isfinite(scale) or scale <= 0:
        raise ValueError("Grid scale must be positive and finite.")
    major_step = 80.0
    fade_start, fade_end = .65, 2.2
    # Repeat the same fade whenever a fourfold zoom promotes the finer grid.
    while scale < fade_start:
        major_step *= GRID_SUBDIVISIONS
        scale *= GRID_SUBDIVISIONS
    while scale >= fade_start * GRID_SUBDIVISIONS:
        major_step /= GRID_SUBDIVISIONS
        scale /= GRID_SUBDIVISIONS

    # Keep the existing contrast steps so stronger lines appear at the same zoom.
    contrast_steps, shade_per_step = 12, 2
    major_contrast = contrast_steps * shade_per_step
    minor_step = major_step / GRID_SUBDIVISIONS
    minor_steps = round(contrast_steps * (scale - fade_start) / (fade_end - fade_start))
    minor_contrast = minor_steps * shade_per_step
    if minor_contrast >= major_contrast:
        return ((minor_step, major_contrast),)
    if minor_contrast > major_contrast * .2:
        return ((major_step, major_contrast), (minor_step, minor_contrast))
    return ((major_step, major_contrast),)


def visible_grid_step(scale: float) -> float:
    return visible_grid_layers(scale)[-1][0]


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

    def resize_guides(self, bounds: QRectF, axis: int) -> list[QLineF]:
        horizontal = axis == 0
        return self.guides(_project(bounds, horizontal).across, 0, horizontal)


def _project(rect: QRectF, horizontal: bool) -> _Projection:
    x = _Span(rect.left(), rect.right())
    y = _Span(rect.top(), rect.bottom())
    return _Projection(x, y) if horizontal else _Projection(y, x)


def _object_candidates(
    moving: _Projection, neighbors: list[_Projection], pair_index=None, tolerance=0.0,
    resize_side=None,
) -> Iterator[_Candidate]:
    relevant = []
    for neighbor in neighbors:
        across = moving.across.overlap(neighbor.across)
        if across.end > across.start:
            relevant.append(neighbor)
        sources = ((moving.along.start, moving.along.end) if resize_side is None else
                   (moving.along.end if resize_side else moving.along.start,))
        edges = product(
            sources,
            (neighbor.along.start, neighbor.along.end),
        )
        for source, target in edges:
            yield _Candidate(target - source, 0, alignment=(target, neighbor.across))
        target = neighbor.along.center
        yield _Candidate((target - moving.along.center) * (1 if resize_side is None else 2),
                         0, alignment=(target, neighbor.across))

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
        if resize_side is None or resize_side == 1:
            yield _Candidate(
                before - width - moving.along.start,
                1,
                ((before, baseline, left.start, baseline), (left.end, baseline, right.start, baseline)),
            )
        if resize_side is None or resize_side == 0:
            yield _Candidate(
                after - moving.along.start,
                1,
                ((left.end, baseline, right.start, baseline), (right.end, baseline, after, baseline)),
            )
        if gap > width:
            middle = left.end + (gap - width) / 2
            delta = middle - moving.along.start
            start = middle if resize_side is None else moving.along.start + (2 * delta if not resize_side else 0)
            end = middle + width if resize_side is None else moving.along.end + (2 * delta if resize_side else 0)
            yield _Candidate(
                delta * (1 if resize_side is None else 2),
                1,
                ((left.end, baseline, start, baseline),
                 (end, baseline, right.start, baseline)),
            )


def _choose(
    moving: _Projection,
    neighbors: list[_Projection],
    tolerance: float,
    grid_step: float | None,
    pair_index=None,
    resize_side=None,
    delta_limits=(-float("inf"), float("inf")),
    prefer_objects=False,
) -> _Candidate:
    candidates = _object_candidates(moving, neighbors, pair_index, tolerance, resize_side)
    if grid_step is not None:
        edges = (moving.along.start, moving.along.end)
        if resize_side is not None:
            edges = (edges[resize_side],)
        candidates = chain(
            (_Candidate(round(edge / grid_step) * grid_step - edge, 2) for edge in edges),
            candidates,
        )
    return min(
        (candidate for candidate in candidates
         if abs(candidate.delta) <= tolerance and delta_limits[0] <= candidate.delta <= delta_limits[1]),
        key=lambda candidate: (
            prefer_objects and candidate.priority == 2,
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

    def snap(self, moving, scale, grid, objects, grid_step=None, locked_axis=None):
        return _snap_axes(moving, scale, grid, grid_step,
                          [(index.neighbors if objects else [], index) for index in self.axes], locked_axis)

    def snap_resize_edge(self, bounds, axis, side, scale, grid_step, objects, size_limits):
        """Find a reachable target for one moving edge of a resizable frame."""
        moving = _project(bounds, axis == 0)
        size = moving.along.end - moving.along.start
        low, high = (limit - size for limit in size_limits)
        limits = (low, high) if side else (-high, -low)
        index = self.axes[axis]
        return _choose(moving, index.neighbors if objects else [], SCREEN_TOLERANCE / scale,
                       grid_step, index, resize_side=side, delta_limits=limits, prefer_objects=True)

    def snap_resize(self, moving, corner, scale, grid, objects, grid_step,
                    factor_limits=(-float('inf'), float('inf'))):
        """Correct the active corner along its aspect-ratio diagonal."""
        if not isfinite(scale) or scale <= 0 or moving.isEmpty():
            return SnapResult(0, 0, [])
        axes = [_project(moving, horizontal) for horizontal in (True, False)]
        directions = [2 * side - 1 for side in corner]
        sizes = [moving.width(), moving.height()]
        candidates = []
        for axis_number, (axis, index, side, size) in enumerate(zip(axes, self.axes, corner, sizes)):
            edge = axis.along.end if side else axis.along.start
            targets = []
            if grid:
                targets.append(_Candidate(round(edge / grid_step) * grid_step - edge, 2))
            if objects:
                targets.extend(_object_candidates(axis, index.neighbors, index,
                                                  SCREEN_TOLERANCE / scale, resize_side=side))
            for candidate in targets:
                factor = candidate.delta / (directions[axis_number] * size)
                if not factor_limits[0] <= factor <= factor_limits[1]:
                    continue
                corrections = [factor * direction * length for direction, length in zip(directions, sizes)]
                distance = max(abs(value) for value in corrections)
                if distance <= SCREEN_TOLERANCE / scale:
                    candidates.append((distance, candidate.priority, factor, axis_number, candidate))
        if not candidates:
            return SnapResult(0, 0, [])
        _, _, factor, axis_number, candidate = min(candidates, key=lambda c: c[:4])
        dx, dy = [factor * direction * length for direction, length in zip(directions, sizes)]
        # The center of the perpendicular span changes by half the corner correction.
        across = axes[axis_number].across
        correction = (dy if axis_number == 0 else dx)
        other_side = corner[1 - axis_number]
        final_across = _Span(across.start + (correction if not other_side else 0),
                             across.end + (correction if other_side else 0))
        return SnapResult(dx, dy, candidate.guides(final_across, 0, axis_number == 0))


def _snap_axes(moving, scale, grid, grid_step, neighbors_by_axis, locked_axis=None):
    if not isfinite(scale) or scale <= 0:
        return SnapResult(0, 0, [])
    if grid_step is None:
        grid_step = visible_grid_step(scale)
    step = grid_step if grid and isfinite(grid_step) and grid_step > 0 else None
    bounds = moving.normalized()
    axes = [_project(bounds, horizontal) for horizontal in (True, False)]
    x, y = [(_choose(axis, neighbors, 0, None, index) if number == locked_axis else
             _choose(axis, neighbors, SCREEN_TOLERANCE / scale, step, index))
            for number, (axis, (neighbors, index)) in enumerate(zip(axes, neighbors_by_axis))]
    guides = x.guides(axes[0].across, y.delta, True) + y.guides(axes[1].across, x.delta, False)
    return SnapResult(x.delta, y.delta, guides)


def snap(
    moving: QRectF,
    neighbors: list[QRectF],
    scale: float,
    grid: bool,
    objects: bool,
    grid_step: float | None = None,
) -> SnapResult:
    """Snap a scene bounding rectangle, using a positive scene-to-screen zoom factor.

    Pass the union of the selected objects for a group drag and omit them from
    neighbors. Grid snapping considers both edges of the moving bounds on each axis.
    """
    others = [neighbor.normalized() for neighbor in neighbors] if objects else []
    projections = [([_project(other, horizontal) for other in others], None)
                   for horizontal in (True, False)]
    return _snap_axes(moving, scale, grid, grid_step, projections)
