from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class NthLineInterval:
    nth_line: int
    interval_m: int


@dataclass(frozen=True)
class ZoomInterval:
    minzoom: int
    maxzoom: int
    interval_m: int


def classify_nth_line(height_m: int, intervals: list[NthLineInterval]) -> int:
    """Return the contour index class for an elevation."""
    for interval in sorted(intervals, key=lambda item: item.interval_m, reverse=True):
        if interval.interval_m > 0 and height_m % interval.interval_m == 0:
            return interval.nth_line
    return 0


def zoom_interval_for_zoom(zoom: int, intervals: list[ZoomInterval]) -> ZoomInterval:
    matches = [item for item in intervals if item.minzoom <= zoom <= item.maxzoom]
    if not matches:
        raise ValueError(f"No contour interval configured for zoom {zoom}")
    if len(matches) > 1:
        raise ValueError(f"Multiple contour intervals configured for zoom {zoom}")
    return matches[0]


def is_height_visible_at_zoom(height_m: int, zoom: int, intervals: list[ZoomInterval]) -> bool:
    interval = zoom_interval_for_zoom(zoom, intervals)
    return interval.interval_m > 0 and height_m % interval.interval_m == 0

