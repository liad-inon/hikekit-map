#!/usr/bin/env bash
set -euo pipefail

CONFIG_PATH="${PLANIMETRIC_CONFIG:-/config/planimetric_builder.json}"
PREPARED_DIR="/work/prepared"
SOURCE_TILESET="/opt/openmaptiles_fork"
WORK_TILESET="/work/tileset"

python3 /opt/planimetric_builder/parse_config.py "$CONFIG_PATH" "$PREPARED_DIR"
# shellcheck disable=SC1091
. "$PREPARED_DIR/run.env"

rm -rf "$WORK_TILESET"
mkdir -p "$WORK_TILESET"
cp -a "$SOURCE_TILESET/." "$WORK_TILESET/"

cd "$WORK_TILESET"

rm -rf /tileset
ln -s "$WORK_TILESET" /tileset

for link in \
  "/export:$WORK_TILESET/data" \
  "/import:$WORK_TILESET/data" \
  "/mapping:$WORK_TILESET/build" \
  "/sql:$WORK_TILESET/build/sql" \
  "/cache:$WORK_TILESET/cache" \
  "/style:$WORK_TILESET/style"; do
  target="${link#*:}"
  path="${link%%:*}"
  rm -rf "$path"
  ln -s "$target" "$path"
done

export BBOX
export MIN_ZOOM
export MAX_ZOOM
export TILESET_MIN_ZOOM="$MIN_ZOOM"
export TILESET_MAX_ZOOM="$MAX_ZOOM"
export MBTILES_FILE
export COPY_CONCURRENCY
export MAX_PARALLEL_PSQL
export AREA="$AREA_ID"
export area="$AREA_ID"

SOURCE_PBF="$WORK_TILESET/data/${AREA_ID}.source.osm.pbf"
PBF_FILE="$WORK_TILESET/data/${AREA_ID}.osm.pbf"
BBOX_FILE="$WORK_TILESET/data/${AREA_ID}.bbox"

rm -rf "$WORK_TILESET/build"/*

mkdir -p \
  "$WORK_TILESET/build/sql/parallel" \
  "$WORK_TILESET/build/openmaptiles.tm2source" \
  "$WORK_TILESET/build/style" \
  "$WORK_TILESET/data" \
  "$WORK_TILESET/cache" \
  /work/downloads \
  "$(dirname "$OUTPUT_PATH")"

printf '%s\n' "$BBOX" > "$BBOX_FILE"

case "$SOURCE_TYPE" in
  geofabrik)
    if [[ ! -f "$SOURCE_PBF" ]]; then
      download-osm geofabrik "$SOURCE_AREA" --bbox "$WORK_TILESET/data/${AREA_ID}.source.bbox" --output "$SOURCE_PBF"
    fi
    ;;
  url)
    if [[ ! -f "$SOURCE_PBF" ]]; then
      curl -fL "$SOURCE_URL" -o "$SOURCE_PBF"
    fi
    ;;
  *)
    echo "Unsupported SOURCE_TYPE: $SOURCE_TYPE" >&2
    exit 1
    ;;
esac

if [[ "$SOURCE_PBF" != "$PBF_FILE" ]]; then
  cp "$SOURCE_PBF" "$PBF_FILE"
fi

generate-tm2source openmaptiles.yaml > "$WORK_TILESET/build/openmaptiles.tm2source/data.yml"
generate-imposm3 openmaptiles.yaml > "$WORK_TILESET/build/mapping.yaml"
generate-sql openmaptiles.yaml --dir "$WORK_TILESET/build/sql"
generate-sqltomvt openmaptiles.yaml --key --gzip --postgis-ver 3.3.4 --function --fname=getmvt >> "$WORK_TILESET/build/sql/run_last.sql"
style-tools recompose openmaptiles.yaml "$WORK_TILESET/build/style/style.json" "$WORK_TILESET/style/style-header.json"
spreet "$WORK_TILESET/style/icons" "$WORK_TILESET/build/style/sprite"
spreet --retina "$WORK_TILESET/style/icons" "$WORK_TILESET/build/style/sprite@2x"

pgwait
import-osm "$PBF_FILE"

if [[ "$IMPORT_WIKIDATA" == "true" ]]; then
  import-wikidata --cache "$WORK_TILESET/cache/wikidata-cache.json" openmaptiles.yaml
fi

import-sql
psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -c "ANALYZE;"

rm -f "$WORK_TILESET/data/$MBTILES_FILE"
generate-tiles
mbtiles-tools meta-generate "$WORK_TILESET/data/$MBTILES_FILE" openmaptiles.yaml --auto-minmax --show-ranges

cp "$WORK_TILESET/data/$MBTILES_FILE" "$OUTPUT_PATH"
echo "Wrote $OUTPUT_PATH"
