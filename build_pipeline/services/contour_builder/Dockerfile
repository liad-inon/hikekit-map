FROM protomaps/go-pmtiles:v1.30.2 AS pmtiles

FROM ghcr.io/osgeo/gdal:ubuntu-full-3.8.5

ARG DEBIAN_FRONTEND=noninteractive
ARG TIPPECANOE_REF=2.59.0

RUN apt-get update \
  && apt-get install -y --no-install-recommends \
    build-essential \
    git \
    libsqlite3-dev \
    python3-pip \
    zlib1g-dev \
  && git clone --depth 1 --branch ${TIPPECANOE_REF} https://github.com/felt/tippecanoe.git /tmp/tippecanoe \
  && make -C /tmp/tippecanoe -j"$(nproc)" \
  && make -C /tmp/tippecanoe install \
  && rm -rf /tmp/tippecanoe \
  && apt-get purge -y --auto-remove build-essential git \
  && rm -rf /var/lib/apt/lists/*

COPY --from=pmtiles /go-pmtiles /usr/local/bin/pmtiles

WORKDIR /app
COPY src ./src

ENV PYTHONPATH=/app/src

ENTRYPOINT ["python3", "-m", "contour_builder"]
