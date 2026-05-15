ARG TOOLS_VERSION=7.2
FROM openmaptiles/openmaptiles-tools:${TOOLS_VERSION}

USER root

ARG CA_CERTIFICATES_VERSION=20250419
ARG CURL_VERSION=8.14.1-2
ARG PYTHON_VERSION=3.13.5-1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates="${CA_CERTIFICATES_VERSION}" \
        curl="${CURL_VERSION}" \
        python3="${PYTHON_VERSION}" \
    && rm -rf /var/lib/apt/lists/*

COPY scripts /opt/planimetric_builder
COPY openmaptiles_fork /opt/openmaptiles_fork
RUN chmod +x /opt/planimetric_builder/entrypoint.sh

WORKDIR /tileset
ENTRYPOINT ["/opt/planimetric_builder/entrypoint.sh"]
