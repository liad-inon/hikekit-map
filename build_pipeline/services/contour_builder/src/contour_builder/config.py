from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from contour_builder.errors import ConfigError
from contour_builder.rules import NthLineInterval, ZoomInterval

DEFAULT_CONFIG = Path("/config/contour_builder.json")
TARGET_CRS = "EPSG:3857"
BOUNDS_CRS = "EPSG:4326"


@dataclass(frozen=True)
class SourceConfig:
    id: str
    path: Path
    elevation_unit: str = "meters"
    bounds: dict[str, Any] | None = None


@dataclass(frozen=True)
class OutputConfig:
    path: Path
    layer_name: str = "contours"


@dataclass(frozen=True)
class SimplifyRule:
    minzoom: int
    maxzoom: int
    tolerance_m: float


@dataclass(frozen=True)
class SmoothingConfig:
    enabled: bool = False
    method: str = "chaikin"
    iterations: int = 1


@dataclass(frozen=True)
class GeometryConfig:
    simplify: list[SimplifyRule] = field(default_factory=list)
    smoothing: SmoothingConfig = field(default_factory=SmoothingConfig)


@dataclass(frozen=True)
class RuntimeConfig:
    workers: int = 1


@dataclass(frozen=True)
class ContourConfig:
    base_interval_m: int = 10
    zoom_intervals: list[ZoomInterval] = field(default_factory=list)
    nth_line_intervals: list[NthLineInterval] = field(default_factory=list)


@dataclass(frozen=True)
class MainConfig:
    output: OutputConfig
    contours: ContourConfig
    geometry: GeometryConfig = field(default_factory=GeometryConfig)
    runtime: RuntimeConfig = field(default_factory=RuntimeConfig)


@dataclass(frozen=True)
class InputConfig:
    sources: list[SourceConfig]


def load_config(path: Path = DEFAULT_CONFIG) -> tuple[MainConfig, InputConfig]:
    try:
        with path.open("r", encoding="utf-8") as stream:
            raw = json.load(stream)
    except FileNotFoundError as exc:
        raise ConfigError(f"Main config not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"Invalid JSON in main config {path}: {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError("Config must be a JSON object")
    return parse_main_config(raw), parse_input_config(raw)


def parse_input_config(raw: dict[str, Any]) -> InputConfig:
    sources_raw = raw.get("sources")
    if not isinstance(sources_raw, list) or not sources_raw:
        raise ConfigError("contour_builder.json must contain a non-empty sources array")

    sources: list[SourceConfig] = []
    seen_ids: set[str] = set()
    for index, item in enumerate(sources_raw):
        if not isinstance(item, dict):
            raise ConfigError(f"sources[{index}] must be an object")
        source_id = _required_str(item, "id", f"sources[{index}]")
        if source_id in seen_ids:
            raise ConfigError(f"Duplicate source id: {source_id}")
        seen_ids.add(source_id)

        source_path = _required_str(item, "path", f"sources[{index}]")
        elevation_unit = item.get("elevation_unit", "meters")
        if elevation_unit not in {"meters", "feet"}:
            raise ConfigError(
                f"sources[{index}].elevation_unit must be 'meters' or 'feet'"
            )

        bounds = item.get("bounds")
        if bounds is not None:
            _validate_geojson_geometry(bounds, f"sources[{index}].bounds")

        sources.append(
            SourceConfig(
                id=source_id,
                path=Path(source_path),
                elevation_unit=elevation_unit,
                bounds=bounds,
            )
        )

    return InputConfig(sources=sources)


def parse_main_config(raw: dict[str, Any]) -> MainConfig:
    output_raw = _required_object(raw, "output")
    output = OutputConfig(
        path=Path(_required_str(output_raw, "path", "output")),
        layer_name=_optional_str(output_raw, "layer_name", "contours", "output"),
    )

    contours_raw = raw.get("contours", {})
    if not isinstance(contours_raw, dict):
        raise ConfigError("contours must be an object")
    contours = ContourConfig(
        base_interval_m=_positive_int(
            contours_raw.get("base_interval_m", 10), "contours.base_interval_m"
        ),
        zoom_intervals=_parse_zoom_intervals(contours_raw.get("zoom_intervals")),
        nth_line_intervals=_parse_nth_line_intervals(
            contours_raw.get("nth_line_intervals")
        ),
    )
    _validate_zoom_coverage(contours.zoom_intervals)

    geometry_raw = raw.get("geometry", {})
    if not isinstance(geometry_raw, dict):
        raise ConfigError("geometry must be an object")
    geometry = GeometryConfig(
        simplify=_parse_simplify_rules(geometry_raw.get("simplify", [])),
        smoothing=_parse_smoothing(geometry_raw.get("smoothing", {})),
    )

    runtime_raw = raw.get("runtime", {})
    if not isinstance(runtime_raw, dict):
        raise ConfigError("runtime must be an object")
    runtime = RuntimeConfig(
        workers=_positive_int(runtime_raw.get("workers", 1), "runtime.workers")
    )

    return MainConfig(
        output=output,
        contours=contours,
        geometry=geometry,
        runtime=runtime,
    )


def _parse_zoom_intervals(raw: Any) -> list[ZoomInterval]:
    if not isinstance(raw, list) or not raw:
        raise ConfigError("contours.zoom_intervals must be a non-empty array")
    intervals = []
    for index, item in enumerate(raw):
        context = f"contours.zoom_intervals[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{context} must be an object")
        minzoom = _non_negative_int(item.get("minzoom"), f"{context}.minzoom")
        maxzoom = _non_negative_int(item.get("maxzoom"), f"{context}.maxzoom")
        interval_m = _positive_int(item.get("interval_m"), f"{context}.interval_m")
        if maxzoom < minzoom:
            raise ConfigError(f"{context}.maxzoom must be >= minzoom")
        intervals.append(ZoomInterval(minzoom, maxzoom, interval_m))
    return intervals


def _parse_nth_line_intervals(raw: Any) -> list[NthLineInterval]:
    if raw is None:
        raw = [
            {"nth_line": 10, "interval_m": 100},
            {"nth_line": 5, "interval_m": 50},
            {"nth_line": 2, "interval_m": 20},
            {"nth_line": 1, "interval_m": 10},
        ]
    if not isinstance(raw, list) or not raw:
        raise ConfigError("contours.nth_line_intervals must be a non-empty array")
    intervals = []
    for index, item in enumerate(raw):
        context = f"contours.nth_line_intervals[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{context} must be an object")
        intervals.append(
            NthLineInterval(
                nth_line=_positive_int(item.get("nth_line"), f"{context}.nth_line"),
                interval_m=_positive_int(item.get("interval_m"), f"{context}.interval_m"),
            )
        )
    return intervals


def _parse_simplify_rules(raw: Any) -> list[SimplifyRule]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError("geometry.simplify must be an array")
    rules = []
    for index, item in enumerate(raw):
        context = f"geometry.simplify[{index}]"
        if not isinstance(item, dict):
            raise ConfigError(f"{context} must be an object")
        minzoom = _non_negative_int(item.get("minzoom"), f"{context}.minzoom")
        maxzoom = _non_negative_int(item.get("maxzoom"), f"{context}.maxzoom")
        if maxzoom < minzoom:
            raise ConfigError(f"{context}.maxzoom must be >= minzoom")
        tolerance = item.get("tolerance_m")
        if not isinstance(tolerance, (int, float)) or tolerance < 0:
            raise ConfigError(f"{context}.tolerance_m must be a non-negative number")
        rules.append(SimplifyRule(minzoom, maxzoom, float(tolerance)))
    return rules


def _parse_smoothing(raw: Any) -> SmoothingConfig:
    if raw is None:
        return SmoothingConfig()
    if not isinstance(raw, dict):
        raise ConfigError("geometry.smoothing must be an object")
    enabled = bool(raw.get("enabled", False))
    method = _optional_str(raw, "method", "chaikin", "geometry.smoothing")
    if method != "chaikin":
        raise ConfigError("Only geometry.smoothing.method 'chaikin' is supported")
    iterations = _positive_int(raw.get("iterations", 1), "geometry.smoothing.iterations")
    return SmoothingConfig(enabled=enabled, method=method, iterations=iterations)


def _validate_zoom_coverage(intervals: list[ZoomInterval]) -> None:
    seen: set[int] = set()
    for interval in intervals:
        for zoom in range(interval.minzoom, interval.maxzoom + 1):
            if zoom in seen:
                raise ConfigError(f"Multiple contour intervals configured for zoom {zoom}")
            seen.add(zoom)


def _validate_geojson_geometry(value: Any, context: str) -> None:
    if not isinstance(value, dict):
        raise ConfigError(f"{context} must be an inline GeoJSON geometry object")
    geom_type = value.get("type")
    if geom_type not in {
        "Point",
        "MultiPoint",
        "LineString",
        "MultiLineString",
        "Polygon",
        "MultiPolygon",
        "GeometryCollection",
    }:
        raise ConfigError(f"{context}.type is not a supported GeoJSON geometry type")
    if geom_type == "GeometryCollection":
        if not isinstance(value.get("geometries"), list):
            raise ConfigError(f"{context}.geometries must be an array")
        return
    if "coordinates" not in value:
        raise ConfigError(f"{context}.coordinates is required")


def _required_object(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw.get(key)
    if not isinstance(value, dict):
        raise ConfigError(f"{key} must be an object")
    return value


def _required_str(raw: dict[str, Any], key: str, context: str) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{context}.{key} must be a non-empty string")
    return value


def _optional_str(raw: dict[str, Any], key: str, default: str, context: str) -> str:
    value = raw.get(key, default)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"{context}.{key} must be a non-empty string")
    return value


def _positive_int(value: Any, context: str) -> int:
    if not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{context} must be a positive integer")
    return value


def _non_negative_int(value: Any, context: str) -> int:
    if not isinstance(value, int) or value < 0:
        raise ConfigError(f"{context} must be a non-negative integer")
    return value
