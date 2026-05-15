# Contour Builder

`contour-builder` is a standalone Dockerized batch service that turns DEM
GeoTIFF files into a PMTiles contour overlay. It runs once, writes the configured
artifact, and exits. It does not serve tiles.

## Container Contract

The service expects three filesystem locations inside the container:

- `/input`: read-only DEM input files.
- `/config/contour_builder.json`: service configuration.
- `/output`: writable output directory for the PMTiles artifact.

The default config writes:

```text
/output/contours.pmtiles
```

## Run From Scratch

Build the image from this service directory:

```bash
docker build -t contour-builder .
```

Prepare local folders:

```bash
mkdir -p ./work/input ./work/config ./work/output
```

Put DEM GeoTIFF files in `./work/input`, then create:

```text
./work/config/contour_builder.json
```

Run the service:

```bash
docker run --rm \
  -v "$PWD/work/input:/input:ro" \
  -v "$PWD/work/config:/config:ro" \
  -v "$PWD/work/output:/output" \
  contour-builder
```

On Windows PowerShell:

```powershell
docker run --rm `
  -v "${PWD}\work\input:/input:ro" `
  -v "${PWD}\work\config:/config:ro" `
  -v "${PWD}\work\output:/output" `
  contour-builder
```

After a successful run, read the generated artifact from `./work/output`.

## Config File

`/config/contour_builder.json` declares DEM sources, output, contour behavior,
geometry processing, and runtime settings.

```json
{
  "sources": [
    {
      "id": "local_dem",
      "path": "/input/dem.tif",
      "elevation_unit": "meters",
      "bounds": {
        "type": "Polygon",
        "coordinates": [
          [
            [35.0, 32.0],
            [35.5, 32.0],
            [35.5, 32.5],
            [35.0, 32.5],
            [35.0, 32.0]
          ]
        ]
      }
    }
  ],
  "output": {
    "path": "/output/contours.pmtiles",
    "layer_name": "contours"
  },
  "contours": {
    "base_interval_m": 10,
    "zoom_intervals": [
      { "minzoom": 0, "maxzoom": 8, "interval_m": 200 },
      { "minzoom": 9, "maxzoom": 11, "interval_m": 100 },
      { "minzoom": 12, "maxzoom": 13, "interval_m": 50 },
      { "minzoom": 14, "maxzoom": 15, "interval_m": 20 },
      { "minzoom": 16, "maxzoom": 18, "interval_m": 10 }
    ],
    "nth_line_intervals": [
      { "nth_line": 10, "interval_m": 100 },
      { "nth_line": 5, "interval_m": 50 },
      { "nth_line": 2, "interval_m": 20 },
      { "nth_line": 1, "interval_m": 10 }
    ]
  },
  "geometry": {
    "simplify": [
      { "minzoom": 0, "maxzoom": 8, "tolerance_m": 80 },
      { "minzoom": 9, "maxzoom": 11, "tolerance_m": 40 },
      { "minzoom": 12, "maxzoom": 14, "tolerance_m": 15 },
      { "minzoom": 15, "maxzoom": 18, "tolerance_m": 5 }
    ],
    "smoothing": {
      "enabled": false,
      "method": "chaikin",
      "iterations": 1
    }
  },
  "runtime": {
    "workers": 4
  }
}
```

### Sources

- `id`: unique source id used in logs and temporary file names.
- `path`: path to a GeoTIFF inside the container, usually under `/input`.
- `elevation_unit`: optional, either `meters` or `feet`; defaults to `meters`.
- `bounds`: optional inline GeoJSON geometry used as a cutline.

Bounds are interpreted as `EPSG:4326`. DEM CRS is read from the GeoTIFF. If
`elevation_unit` is `feet`, elevations are converted to meters before contouring.

When multiple sources are configured, the service normalizes them to `EPSG:3857`
and builds a temporary VRT mosaic before contour generation.

### Output

- `output.path`: final PMTiles path inside the container.
- `output.layer_name`: vector tile layer name.

### Contours

- `base_interval_m`: base contour interval passed to `gdal_contour`.
- `zoom_intervals`: per-zoom visible contour interval. Zoom ranges must not overlap.
- `nth_line_intervals`: assigns each feature an `nth_line` class based on height.

### Geometry

- `geometry.simplify`: per-zoom simplification tolerance in projected meters.
- `geometry.smoothing.enabled`: enables Chaikin smoothing for line geometries.
- `geometry.smoothing.method`: must be `chaikin`.
- `geometry.smoothing.iterations`: number of smoothing passes.

### Runtime

- `runtime.workers`: worker/thread count passed to GDAL normalization.

## Output Tiles

The generated PMTiles archive contains one vector layer named by
`output.layer_name`. Contour features include:

- `height`: contour elevation in meters.
- `nth_line`: index-line class derived from `nth_line_intervals`.

The output is always PMTiles. The working CRS is `EPSG:3857`; tile geometries are
written in the coordinate system expected by vector tiles.

## Processing Steps

The service:

1. Validates each DEM source and CRS metadata.
2. Warps sources to `EPSG:3857`, optionally clipping to `bounds`.
3. Converts feet to meters when requested.
4. Builds a VRT mosaic when multiple sources are present.
5. Generates base contours with `gdal_contour`.
6. Adds `height` and `nth_line` attributes.
7. Emits zoom-specific GeoJSON for Tippecanoe.
8. Builds MBTiles with Tippecanoe.
9. Converts MBTiles to PMTiles and atomically replaces the output artifact.

## Runtime Tools

The Docker image includes GDAL, GDAL Python bindings, `gdal_contour`, `ogr2ogr`,
Tippecanoe, and PMTiles tooling. The host only needs Docker.
