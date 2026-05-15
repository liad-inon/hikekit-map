from __future__ import annotations

import json
import logging
import math
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from contour_builder.config import (
    TARGET_CRS,
    InputConfig,
    MainConfig,
    SimplifyRule,
    SourceConfig,
)
from contour_builder.errors import PipelineError
from contour_builder.rules import classify_nth_line, is_height_visible_at_zoom
from contour_builder.tools import atomic_replace, require_tools, run_command

LOGGER = logging.getLogger(__name__)
NODATA_VALUE = "-9999"
PROGRESS_LOG_SECONDS = 10


def run_pipeline(main_config: MainConfig, input_config: InputConfig) -> None:
    require_tools(
        [
            "gdalinfo",
            "gdalwarp",
            "gdalbuildvrt",
            "gdal_contour",
            "gdal_calc.py",
            "tippecanoe",
            "pmtiles",
        ]
    )

    with tempfile.TemporaryDirectory(prefix="contour-builder-") as temp_name:
        temp_dir = Path(temp_name)
        LOGGER.info("Using temporary directory %s", temp_dir)

        validate_sources(input_config.sources)
        normalized = normalize_sources(input_config.sources, main_config, temp_dir)
        raster = build_working_raster(normalized, temp_dir)
        contours = generate_base_contours(raster, main_config, temp_dir)
        enriched = enrich_contours(contours, main_config, temp_dir)
        tile_input, feature_count = write_tippecanoe_geojson(
            enriched, main_config, temp_dir
        )
        mbtiles = generate_mbtiles(tile_input, feature_count, main_config, temp_dir)
        package_pmtiles(mbtiles, main_config, temp_dir)


def validate_sources(sources: list[SourceConfig]) -> None:
    LOGGER.info("Validating %s DEM source(s)", len(sources))
    try:
        from osgeo import gdal
    except ImportError as exc:
        raise PipelineError("GDAL Python bindings are not available") from exc

    for source in sources:
        LOGGER.info("Validating source %s at %s", source.id, source.path)
        if not source.path.exists():
            raise PipelineError(f"validate DEM: source {source.id} not found: {source.path}")
        dataset = gdal.Open(str(source.path))
        if dataset is None:
            raise PipelineError(f"validate DEM: source {source.id} is not a readable GeoTIFF")
        projection = dataset.GetProjectionRef()
        if not projection:
            raise PipelineError(f"validate DEM: source {source.id} has no CRS metadata")
        if dataset.RasterCount < 1:
            raise PipelineError(f"validate DEM: source {source.id} has no raster bands")
        dataset = None


def normalize_sources(
    sources: list[SourceConfig], main_config: MainConfig, temp_dir: Path
) -> list[Path]:
    LOGGER.info("Normalizing DEM source(s) to %s", TARGET_CRS)
    normalized_paths: list[Path] = []
    for source in sources:
        LOGGER.info("Normalizing source %s", source.id)
        bounds_path = None
        if source.bounds is not None:
            bounds_path = temp_dir / f"{source.id}_bounds.geojson"
            _write_bounds_geojson(source.bounds, bounds_path)

        warped_path = temp_dir / f"{source.id}_warped.tif"
        warp_command = [
            "gdalwarp",
            "-overwrite",
            "-t_srs",
            TARGET_CRS,
            "-dstnodata",
            NODATA_VALUE,
            "-multi",
            "-wo",
            f"NUM_THREADS={main_config.runtime.workers}",
            "-of",
            "GTiff",
        ]
        if bounds_path is not None:
            warp_command.extend(
                [
                    "-cutline",
                    str(bounds_path),
                    "-crop_to_cutline",
                ]
            )
        warp_command.extend([str(source.path), str(warped_path)])
        run_command(warp_command, f"normalize {source.id}")

        if source.elevation_unit == "feet":
            meters_path = temp_dir / f"{source.id}_meters.tif"
            run_command(
                [
                    "gdal_calc.py",
                    "-A",
                    str(warped_path),
                    "--outfile",
                    str(meters_path),
                    "--calc",
                    "A*0.3048",
                    f"--NoDataValue={NODATA_VALUE}",
                    "--type",
                    "Float32",
                    "--overwrite",
                ],
                f"convert feet to meters {source.id}",
            )
            normalized_paths.append(meters_path)
        else:
            normalized_paths.append(warped_path)

    return normalized_paths


def build_working_raster(normalized_paths: list[Path], temp_dir: Path) -> Path:
    if len(normalized_paths) == 1:
        return normalized_paths[0]
    vrt_path = temp_dir / "normalized_mosaic.vrt"
    run_command(
        [
            "gdalbuildvrt",
            "-srcnodata",
            NODATA_VALUE,
            "-vrtnodata",
            NODATA_VALUE,
            str(vrt_path),
            *[str(path) for path in normalized_paths],
        ],
        "build VRT mosaic",
    )
    return vrt_path


def generate_base_contours(
    raster: Path, main_config: MainConfig, temp_dir: Path
) -> Path:
    LOGGER.info(
        "Generating base contours at %sm interval",
        main_config.contours.base_interval_m,
    )
    output_path = temp_dir / "base_contours.gpkg"
    run_command(
        [
            "gdal_contour",
            "-a",
            "height",
            "-i",
            str(main_config.contours.base_interval_m),
            "-f",
            "GPKG",
            "-nln",
            main_config.output.layer_name,
            str(raster),
            str(output_path),
        ],
        "generate base contours",
    )
    return output_path


def enrich_contours(contours_path: Path, main_config: MainConfig, temp_dir: Path) -> Path:
    LOGGER.info("Enriching contour attributes")
    try:
        from osgeo import ogr
    except ImportError as exc:
        raise PipelineError("OGR Python bindings are not available") from exc

    enriched_path = temp_dir / "enriched_contours.gpkg"
    run_command(
        [
            "ogr2ogr",
            "-f",
            "GPKG",
            str(enriched_path),
            str(contours_path),
            "-nln",
            main_config.output.layer_name,
        ],
        "copy contours for enrichment",
    )

    dataset = ogr.Open(str(enriched_path), update=1)
    if dataset is None:
        raise PipelineError("attribute enrichment: could not open contour dataset")
    layer = dataset.GetLayerByName(main_config.output.layer_name)
    if layer is None:
        raise PipelineError("attribute enrichment: contour layer is missing")

    layer_defn = layer.GetLayerDefn()
    if layer_defn.GetFieldIndex("nth_line") == -1:
        field = ogr.FieldDefn("nth_line", ogr.OFTInteger)
        if layer.CreateField(field) != 0:
            raise PipelineError("attribute enrichment: failed to create nth_line field")

    total = _safe_layer_count(layer)
    processed = 0
    last_progress = time.monotonic()
    for feature in layer:
        height = _coerce_height(feature.GetField("height"))
        feature.SetField("height", height)
        feature.SetField(
            "nth_line",
            classify_nth_line(height, main_config.contours.nth_line_intervals),
        )
        layer.SetFeature(feature)
        processed += 1
        last_progress = _log_timed_progress(
            "Enriching contour attributes",
            processed,
            total,
            last_progress,
        )

    LOGGER.info("Enriched %s contour feature(s)", processed)
    dataset = None
    return enriched_path


def write_tippecanoe_geojson(
    contours_path: Path, main_config: MainConfig, temp_dir: Path
) -> tuple[Path, int]:
    LOGGER.info("Writing zoom-filtered Tippecanoe input")
    try:
        from osgeo import ogr, osr
    except ImportError as exc:
        raise PipelineError("OGR Python bindings are not available") from exc

    dataset = ogr.Open(str(contours_path))
    if dataset is None:
        raise PipelineError("tile input: could not open enriched contours")
    layer = dataset.GetLayerByName(main_config.output.layer_name)
    if layer is None:
        raise PipelineError("tile input: contour layer is missing")

    target_srs = osr.SpatialReference()
    target_srs.ImportFromEPSG(4326)
    source_srs = layer.GetSpatialRef()
    transform = None
    if source_srs is not None:
        source_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        target_srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        transform = osr.CoordinateTransformation(source_srs, target_srs)

    output_path = temp_dir / "tippecanoe_contours.geojson"
    total = _safe_layer_count(layer)
    processed = 0
    feature_count = 0
    last_progress = time.monotonic()
    with output_path.open("w", encoding="utf-8") as stream:
        stream.write('{"type":"FeatureCollection","features":[\n')
        first = True
        for feature in layer:
            processed += 1
            height = _coerce_height(feature.GetField("height"))
            geometry = feature.GetGeometryRef()
            if geometry is None or geometry.IsEmpty():
                last_progress = _log_timed_progress(
                    "Writing zoom-filtered Tippecanoe input",
                    processed,
                    total,
                    last_progress,
                    f"emitted {feature_count}",
                )
                continue
            for zoom in _configured_zooms(main_config):
                if not is_height_visible_at_zoom(
                    height, zoom, main_config.contours.zoom_intervals
                ):
                    continue
                zoom_geometry = geometry.Clone()
                zoom_geometry = _simplify_for_zoom(zoom_geometry, zoom, main_config)
                zoom_geometry = _smooth_for_zoom(zoom_geometry, main_config)
                if transform is not None:
                    zoom_geometry.Transform(transform)
                if zoom_geometry is None or zoom_geometry.IsEmpty():
                    continue
                item = {
                    "type": "Feature",
                    "properties": {
                        "height": height,
                        "nth_line": int(feature.GetField("nth_line") or 0),
                    },
                    "tippecanoe": {
                        "layer": main_config.output.layer_name,
                        "minzoom": zoom,
                        "maxzoom": zoom,
                    },
                    "geometry": json.loads(zoom_geometry.ExportToJson()),
                }
                if not first:
                    stream.write(",\n")
                json.dump(item, stream, separators=(",", ":"))
                first = False
                feature_count += 1
            last_progress = _log_timed_progress(
                "Writing zoom-filtered Tippecanoe input",
                processed,
                total,
                last_progress,
                f"emitted {feature_count}",
            )
        stream.write("\n]}\n")

    LOGGER.info("Prepared %s zoom-specific contour feature(s)", feature_count)
    return output_path, feature_count


def generate_mbtiles(
    tile_input: Path, feature_count: int, main_config: MainConfig, temp_dir: Path
) -> Path:
    zooms = _configured_zooms(main_config)
    mbtiles_path = temp_dir / "contours.mbtiles"
    if feature_count == 0:
        LOGGER.info("No contours matched output rules; writing empty MBTiles")
        _write_empty_mbtiles(mbtiles_path, main_config)
        return mbtiles_path

    command = [
        "tippecanoe",
        "-o",
        str(mbtiles_path),
        "-Z",
        str(min(zooms)),
        "-z",
        str(max(zooms)),
        "--force",
        "--no-feature-limit",
        "--no-tile-size-limit",
        "--read-parallel",
        str(tile_input),
    ]
    run_command(command, "generate MVT MBTiles")
    return mbtiles_path


def package_pmtiles(mbtiles: Path, main_config: MainConfig, temp_dir: Path) -> None:
    final_temp = temp_dir / "contours.pmtiles"
    run_command(
        ["pmtiles", "convert", str(mbtiles), str(final_temp)],
        "package PMTiles",
    )
    atomic_replace(final_temp, main_config.output.path)
    LOGGER.info("Wrote PMTiles artifact to %s", main_config.output.path)


def _write_bounds_geojson(bounds: dict[str, Any], path: Path) -> None:
    feature_collection = {
        "type": "FeatureCollection",
        "name": "bounds",
        "crs": {
            "type": "name",
            "properties": {"name": f"urn:ogc:def:crs:OGC:1.3:CRS84"},
        },
        "features": [
            {
                "type": "Feature",
                "properties": {},
                "geometry": bounds,
            }
        ],
    }
    path.write_text(json.dumps(feature_collection), encoding="utf-8")


def _write_empty_mbtiles(path: Path, main_config: MainConfig) -> None:
    connection = sqlite3.connect(path)
    try:
        connection.execute(
            "CREATE TABLE metadata (name TEXT NOT NULL UNIQUE, value TEXT)"
        )
        connection.execute(
            "CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, "
            "tile_row INTEGER, tile_data BLOB)"
        )
        connection.execute(
            "CREATE UNIQUE INDEX tile_index ON tiles "
            "(zoom_level, tile_column, tile_row)"
        )
        metadata = {
            "name": main_config.output.layer_name,
            "type": "overlay",
            "version": "1",
            "description": "Empty contour tile artifact",
            "format": "pbf",
            "json": json.dumps(
                {
                    "vector_layers": [
                        {
                            "id": main_config.output.layer_name,
                            "description": "Contour lines",
                            "fields": {
                                "height": "Number",
                                "nth_line": "Number",
                            },
                        }
                    ]
                },
                separators=(",", ":"),
            ),
        }
        connection.executemany(
            "INSERT INTO metadata (name, value) VALUES (?, ?)",
            metadata.items(),
        )
        connection.commit()
    finally:
        connection.close()


def _configured_zooms(main_config: MainConfig) -> list[int]:
    zooms: set[int] = set()
    for interval in main_config.contours.zoom_intervals:
        zooms.update(range(interval.minzoom, interval.maxzoom + 1))
    if not zooms:
        raise PipelineError("No zoom levels configured")
    return sorted(zooms)


def _simplify_for_zoom(geometry: Any, zoom: int, main_config: MainConfig) -> Any:
    rule = _simplify_rule_for_zoom(main_config.geometry.simplify, zoom)
    if rule is None or rule.tolerance_m <= 0:
        return geometry
    simplified = geometry.SimplifyPreserveTopology(rule.tolerance_m)
    return simplified if simplified is not None else geometry


def _simplify_rule_for_zoom(rules: list[SimplifyRule], zoom: int) -> SimplifyRule | None:
    matches = [rule for rule in rules if rule.minzoom <= zoom <= rule.maxzoom]
    if not matches:
        return None
    return matches[0]


def _smooth_for_zoom(geometry: Any, main_config: MainConfig) -> Any:
    if not main_config.geometry.smoothing.enabled:
        return geometry
    for _ in range(main_config.geometry.smoothing.iterations):
        geometry = _chaikin_geometry(geometry)
    return geometry


def _chaikin_geometry(geometry: Any) -> Any:
    from osgeo import ogr

    geom_name = geometry.GetGeometryName().upper()
    if geom_name == "LINESTRING":
        return _chaikin_line(geometry)
    if geom_name == "MULTILINESTRING":
        multi = ogr.Geometry(ogr.wkbMultiLineString)
        for index in range(geometry.GetGeometryCount()):
            smoothed = _chaikin_line(geometry.GetGeometryRef(index))
            if smoothed is not None and not smoothed.IsEmpty():
                multi.AddGeometry(smoothed)
        return multi
    return geometry


def _chaikin_line(line: Any) -> Any:
    from osgeo import ogr

    count = line.GetPointCount()
    if count < 3:
        return line.Clone()
    points = [line.GetPoint(index) for index in range(count)]
    smoothed = ogr.Geometry(ogr.wkbLineString)
    smoothed.AddPoint(*points[0])
    for start, end in zip(points, points[1:]):
        q = tuple(0.75 * start[i] + 0.25 * end[i] for i in range(3))
        r = tuple(0.25 * start[i] + 0.75 * end[i] for i in range(3))
        smoothed.AddPoint(*q)
        smoothed.AddPoint(*r)
    smoothed.AddPoint(*points[-1])
    return smoothed


def _coerce_height(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, int):
        return value
    numeric = float(value)
    if not math.isfinite(numeric):
        return 0
    return int(round(numeric))


def _safe_layer_count(layer: Any) -> int | None:
    try:
        count = layer.GetFeatureCount()
    except Exception:
        return None
    return count if count >= 0 else None


def _log_timed_progress(
    label: str,
    processed: int,
    total: int | None,
    last_progress: float,
    suffix: str | None = None,
) -> float:
    now = time.monotonic()
    if now - last_progress < PROGRESS_LOG_SECONDS:
        return last_progress

    if total:
        message = f"{label}: processed {processed}/{total}"
    else:
        message = f"{label}: processed {processed}"
    if suffix:
        message = f"{message}, {suffix}"
    LOGGER.info(message)
    return now
