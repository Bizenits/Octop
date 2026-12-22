# Mindpool company server: the upstream Octop image plus the Mindpool
# extension (server role) and the Mindpool theme. Build from the repo root
# after building the theme (bash mindpool/theme/scripts/build.sh):
#
#   docker build -f mindpool/deploy/Dockerfile -t mindpool-server .
#
# BASE can be the published upstream image or one built from this repo with
# deploy/docker/Dockerfile (tag octop:latest). It names the upstream version this
# branch is based on; change it together with the next upstream merge.
ARG BASE=ghcr.io/tencentcloud/octop:1.0.3b14
FROM ${BASE}

COPY mindpool/ext /opt/mindpool/ext
COPY mindpool/VERSION /opt/mindpool/ext/src/mindpool_ext/_product_version.txt
RUN uv pip install --python /app/.venv/bin/python --no-deps /opt/mindpool/ext \
    && /app/.venv/bin/python -c "import mindpool_ext"

COPY mindpool/theme/build/mindpool-workbench /opt/mindpool/theme
COPY mindpool/deploy/mindpool-entrypoint.sh /usr/local/bin/mindpool-entrypoint.sh
RUN chmod +x /usr/local/bin/mindpool-entrypoint.sh

ENV MINDPOOL_ROLE=server \
    OCTOP_THEME=mindpool-workbench

ENTRYPOINT ["mindpool-entrypoint.sh"]
CMD []
