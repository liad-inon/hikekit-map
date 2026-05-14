# MapLibre Style Preview

This demo serves a MapLibre style from `../config/maplibre_style.json` and renders it in a browser with local MapLibre assets.

## Run

```bash
cd demo
npm install
npm start
```

Open <http://localhost:5173>.

The preview watches the style file while the server is running. Valid JSON changes
are pushed to the browser automatically. The server validates the style with the
official MapLibre style-spec validator, and validation or rendering errors are
shown in the server/browser dev consoles.

Use a different style file or port if needed:

```bash
MAPLIBRE_STYLE_PATH=path/to/style.json PORT=8080 npm start
```

The server exposes:

- `/style.json` - the MapLibre style from `config/maplibre_style.json`.
- `/style-status.json` - current style validation status.
- `/events` - live style status events used by the browser.
- `/vendor/maplibre-gl.*` - local MapLibre assets from `node_modules`.
