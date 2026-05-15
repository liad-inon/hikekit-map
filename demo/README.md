# MapLibre Style Preview

This demo serves a MapLibre style from `../config/maplibre_style.json` and renders it in a browser with local MapLibre assets. It can also launch lightweight local tile servers for configured `.mbtiles` and `.pmtiles` files.

## Run

```bash
cd demo
npm install
npm start
```

Open <http://localhost:5173>.

`npm start` starts the map preview site and any configured local tile servers.
The preview watches the style file while the server is running. Valid JSON changes
are pushed to the browser automatically. The server validates the style with the
official MapLibre style-spec validator, and validation or rendering errors are
shown in the server/browser dev consoles.

## Local Sources

Add local tile archives to `../config/demo_local_sources.json`:

```json
{
  "contours": "../build_pipeline/artifacts/contours.mbtiles",
  "basemap": "C:/maps/basemap.pmtiles"
}
```

Each key is a source id. Each value is a relative or absolute path to a
`.mbtiles` or `.pmtiles` file. Relative paths are resolved from the project root,
one directory above `demo`.

MBTiles files are served by `tileserver-gl-light` on `MBTILES_PORT` or `5174`:

```json
{
  "sources": {
    "contours": {
      "type": "vector",
      "url": "http://localhost:5174/data/contours.json"
    }
  }
}
```

PMTiles files are served by `http-server` from their parent directory, starting
at `PMTILES_PORT` or `5175`. The preview registers the PMTiles MapLibre protocol,
so styles can use `pmtiles://` URLs:

```json
{
  "sources": {
    "basemap": {
      "type": "vector",
      "url": "pmtiles://http://localhost:5175/basemap.pmtiles"
    }
  }
}
```

When multiple PMTiles files live in different directories, each directory gets
its own static server on the next available port.

Use a different style file or port if needed:

```bash
MAPLIBRE_STYLE_PATH=path/to/style.json PORT=8080 npm start
```

Use different tile server ports or a different local source config if needed:

```bash
MBTILES_PORT=8081 PMTILES_PORT=8090 LOCAL_SOURCES_CONFIG_PATH=path/to/demo_local_sources.json npm start
```

The server exposes:

- `/style.json` - the MapLibre style from `config/maplibre_style.json`.
- `/style-status.json` - current style validation status.
- `/local-sources.json` - generated metadata for configured local tile sources.
- `/events` - live style status events used by the browser.
- `/vendor/maplibre-gl.*` - local MapLibre assets from `node_modules`.
- `/vendor/pmtiles.js` - local PMTiles browser protocol bundle from `node_modules`.
