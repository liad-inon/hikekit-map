# Planimetric Builder

This service wraps the vendored `openmaptiles_fork` without editing it. The
compose file runs OpenMapTiles' normal PostGIS/import/generate tooling, but keeps
OpenMapTiles build state inside containers and writes the finished MBTiles file
to `build_pipeline/artifacts`.

## Container Contract

- `/opt/openmaptiles_fork`: image-baked copy of `openmaptiles_fork`.
- `/work/tileset`: disposable in-container copy used for OpenMapTiles build,
  data, and cache files.
- `/config/planimetric_builder.json`: area, source, zoom, and output config.
- `/output`: writable artifact directory.

## Config Shape

```json
{
  "area": {
    "id": "ramon_crater",
    "bbox": [34.6310041, 30.48322037, 35.0583576, 30.72518754]
  },
  "source": {
    "type": "geofabrik",
    "area": "israel-and-palestine"
  },
  "tiles": {
    "minzoom": 0,
    "maxzoom": 14
  },
  "output": {
    "path": "/output/planimetric.mbtiles"
  },
  "runtime": {
    "copy_concurrency": 4,
    "max_parallel_psql": 4,
    "import_wikidata": false
  }
}
```

`source.type` may be:

- `geofabrik`: downloads a broader extract by `source.area`.
- `url`: downloads a `.osm.pbf` from `source.url`.

`area.bbox` is `[min_lon, min_lat, max_lon, max_lat]` in WGS84 coordinates. The
same bbox is used for OpenMapTiles tile generation and is written to the area
`.bbox` file expected by OpenMapTiles tooling.

## Run

From this directory:

```bash
docker compose up --build --abort-on-container-exit --exit-code-from planimetric-builder planimetric-builder
```

The result configured by `output.path` appears under:

```text
build_pipeline/artifacts/
```

To delete the stopped containers and their in-container database/build state:

```bash
docker compose down
```
