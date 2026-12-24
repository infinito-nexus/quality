FROM python:3.15-slim-trixie@sha256:0f67aa500f18586fe4e9bb124c4431661e28e5254fddab76027fc8b8fc751b8a AS base

FROM base AS widget
ADD --checksum=sha256:55c563b7441c94b12ef2344636e06c84d66afd455db809735c13eab8253fbb38 \
    https://registry.npmjs.org/altcha/-/altcha-3.5.0.tgz /tmp/altcha.tgz
RUN mkdir /widget \
 && tar -xzf /tmp/altcha.tgz -C /tmp \
    package/dist/external/altcha.min.js package/dist/external/altcha.css package/dist/workers/pbkdf2.js package/LICENSE.txt \
 && cp /tmp/package/dist/external/altcha.min.js /tmp/package/dist/external/altcha.css /tmp/package/dist/workers/pbkdf2.js /widget/ \
 && cp /tmp/package/LICENSE.txt /widget/LICENSE.txt

FROM base AS catalogs
RUN rm -rf /var/lib/apt/lists/* && apt-get -o Acquire::Retries=3 update && apt-get -o Acquire::Retries=3 install --no-install-recommends -y gettext && rm -rf /var/lib/apt/lists/*  # nocheck: coding.dockerfile -- DL3008: the trixie tag fixes the Debian release, whose repository keeps only the current gettext build, so a pinned version breaks the build at its next point release; this stage only compiles the catalogs and ships no gettext
COPY locale /locale
RUN find /locale -name quality.po -execdir msgfmt --output-file=quality.mo quality.po \;

FROM base
WORKDIR /app
COPY service/web/requirements.txt ./
RUN pip install --require-hashes --only-binary :all: --no-cache-dir --no-compile --root-user-action=ignore -r requirements.txt
COPY service/web/quality_web ./quality_web
COPY ansible/roles/web-app-cst-quality-check/files/python/script.py ./launcher.py
COPY ansible/roles/web-app-cst-quality-check/files/python/job_storage.py ./job_storage.py
COPY ansible/roles/web-app-cst-quality-check/files/python/reports.py ./reports.py
COPY --from=widget /widget ./quality_web/static/altcha
COPY --from=catalogs /locale ./quality_web/locale
ARG QUALITY_WEB_PORT
ARG QUALITY_WEB_ID
RUN test -n "${QUALITY_WEB_PORT}" && test -n "${QUALITY_WEB_ID}"
ENV PYTHONDONTWRITEBYTECODE=1 \
    MALLOC_ARENA_MAX=1 \
    QUALITY_WEB_PORT=${QUALITY_WEB_PORT} \
    GUNICORN_CMD_ARGS=--bind=0.0.0.0:${QUALITY_WEB_PORT}
USER ${QUALITY_WEB_ID}:${QUALITY_WEB_ID}
EXPOSE ${QUALITY_WEB_PORT}
HEALTHCHECK --interval=10s --timeout=5s --retries=6 CMD ["python3", "-c", "import os, urllib.request as u; u.urlopen(u.Request('http://127.0.0.1:%s/healthz' % os.environ['QUALITY_WEB_PORT'], headers={'X-Real-IP': '127.0.0.1'}), timeout=4)"]
CMD ["gunicorn", "--workers=1", "--threads=8", "quality_web:create_app('/etc/quality-web/config.json')"]
