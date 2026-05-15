#!/usr/bin/env python3
import json
import os
import re
import sys
from pathlib import Path


def fail(message):
    raise SystemExit(f"planimetric_builder config error: {message}")


def shell_quote(value):
    return "'" + str(value).replace("'", "'\"'\"'") + "'"


def env_name(name):
    return re.sub(r"[^A-Za-z0-9_]", "_", str(name)).upper()


def read_config(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        fail(f"{path} does not exist")
    except json.JSONDecodeError as exc:
        fail(f"{path} is not valid JSON: {exc}")


def parse_bbox(area):
    bbox = area.get("bbox")
    if not isinstance(bbox, list) or len(bbox) != 4:
        fail("area.bbox must be [min_lon, min_lat, max_lon, max_lat]")

    try:
        min_lon, min_lat, max_lon, max_lat = [float(value) for value in bbox]
    except (TypeError, ValueError):
        fail("area.bbox values must be numbers")

    if not -180 <= min_lon <= 180 or not -180 <= max_lon <= 180:
        fail("area.bbox longitudes must be between -180 and 180")
    if not -85.0511 <= min_lat <= 85.0511 or not -85.0511 <= max_lat <= 85.0511:
        fail("area.bbox latitudes must be between -85.0511 and 85.0511")
    if min_lon >= max_lon:
        fail("area.bbox min_lon must be less than max_lon")
    if min_lat >= max_lat:
        fail("area.bbox min_lat must be less than max_lat")

    return min_lon, min_lat, max_lon, max_lat


def main():
    if len(sys.argv) != 3:
        fail("usage: parse_config.py CONFIG_PATH PREPARED_DIR")

    config_path = Path(sys.argv[1])
    prepared_dir = Path(sys.argv[2])
    prepared_dir.mkdir(parents=True, exist_ok=True)

    config = read_config(config_path)
    area = config.get("area") or {}
    source = config.get("source") or {}
    output = config.get("output") or {}
    tiles = config.get("tiles") or {}
    runtime = config.get("runtime") or {}

    area_id = area.get("id")
    if not area_id:
        fail("area.id is required")
    if not re.match(r"^[A-Za-z0-9_.-]+$", area_id):
        fail("area.id may only contain letters, numbers, underscores, dots, and dashes")

    bbox = parse_bbox(area)
    bbox_text = ",".join(f"{value:.8f}".rstrip("0").rstrip(".") for value in bbox)

    output_path = output.get("path", "/output/planimetric.mbtiles")
    if not output_path.startswith("/output/"):
        fail("output.path must be inside /output")
    mbtiles_file = os.path.basename(output_path)
    if not mbtiles_file.endswith(".mbtiles"):
        fail("output.path must end with .mbtiles")

    source_type = source.get("type", "geofabrik")
    values = {
        "AREA_ID": area_id,
        "BBOX": bbox_text,
        "MIN_ZOOM": tiles.get("minzoom", 0),
        "MAX_ZOOM": tiles.get("maxzoom", 14),
        "MBTILES_FILE": mbtiles_file,
        "OUTPUT_PATH": output_path,
        "SOURCE_TYPE": source_type,
        "IMPORT_WIKIDATA": str(runtime.get("import_wikidata", False)).lower(),
        "COPY_CONCURRENCY": runtime.get("copy_concurrency", 4),
        "MAX_PARALLEL_PSQL": runtime.get("max_parallel_psql", 4),
    }

    if source_type == "geofabrik":
        values["SOURCE_AREA"] = source.get("area")
        if not values["SOURCE_AREA"]:
            fail("source.area is required when source.type is geofabrik")
    elif source_type == "url":
        values["SOURCE_URL"] = source.get("url")
        if not values["SOURCE_URL"]:
            fail("source.url is required when source.type is url")
    else:
        fail("source.type must be one of: geofabrik, url")

    env_file = prepared_dir / "run.env"
    env_file.write_text(
        "".join(f"{env_name(key)}={shell_quote(value)}\n" for key, value in values.items()),
        encoding="utf-8",
    )

    print(f"Prepared area {area_id} with BBOX={bbox_text}")


if __name__ == "__main__":
    main()
