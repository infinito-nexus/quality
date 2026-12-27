FROM docker:29.10.2-cli@sha256:cc8dfc3346c62e18fef4a763004e6a4a09edbe23c2796b5a531bc416fea27439
RUN apk add --no-cache python3  # nocheck: coding.dockerfile -- DL3018: the docker:*-cli tag fixes the Alpine release, whose repository keeps only the current python3 build, so a pinned version breaks the build at its next point release
COPY ansible/roles/web-app-cst-quality-check/files/python/script.py /launcher.py
COPY ansible/roles/web-app-cst-quality-check/files/python/job_storage.py /job_storage.py
COPY ansible/roles/web-app-cst-quality-check/files/python/reports.py /reports.py
ENV PYTHONDONTWRITEBYTECODE=1
HEALTHCHECK NONE
ENTRYPOINT ["sh", "-c", "while true; do python3 /launcher.py /etc/quality-check/config.json; sleep 3; done"]
