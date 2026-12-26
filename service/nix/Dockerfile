FROM nixos/nix:2.36.0@sha256:746280551ddc1c72177d1a597c05eacac86dfaa18d5d649bf86411278bcd5470 AS closure
ARG PACKAGE
ARG INFINITO_CACHE_PACKAGE_URL
WORKDIR /build
COPY flake.nix flake.lock ./
RUN test -n "${PACKAGE}" \
 && nix --extra-experimental-features "nix-command flakes" \
    ${INFINITO_CACHE_PACKAGE_URL:+--option extra-substituters "${INFINITO_CACHE_PACKAGE_URL}/repository/raw-nixos-cache" --option trusted-public-keys "cache.nixos.org-1:6NCHdD59X431o0gWypbMrAURkbJ16ZPMQFGspcDShjY="} \
    build "path:/build#${PACKAGE}" --out-link /package \
 && mkdir -p /image/nix/store /image/bin /image/etc/ssl/certs /image/src /image/tmp \
 && nix-store --query --requisites /package > /tmp/closure \
 && while read -r path; do cp -a "$path" /image/nix/store/ || exit 1; done < /tmp/closure \
 && ln -s "$(readlink -f /package)"/bin/* /image/bin/ \
 && chown 65534:65534 /image/src \
 && chmod 1777 /image/tmp

FROM closure AS scan-closure
RUN mkdir -p /image/usr/bin \
 && ln -s /bin/env /image/usr/bin/env \
 && ln -s "$(readlink -f /package)/etc/ssl/certs/ca-bundle.crt" /image/etc/ssl/certs/ca-bundle.crt \
 && ln -s ca-bundle.crt /image/etc/ssl/certs/ca-certificates.crt \
 && printf '#!/bin/sh\nexec python3 -P -c "import sys; from quality.cli import main; sys.exit(main(sys.argv[1:]))" "$@"\n' > /image/bin/quality \
 && chmod 0555 /image/bin/quality

FROM scratch AS scan
COPY --from=scan-closure /image/ /
COPY src /opt/quality/src
COPY rules /opt/quality/rules
COPY .github/workflows/quality.yml /opt/quality/.github/workflows/quality.yml
ENV PATH=/bin \
    PYTHONPATH=/opt/quality/src \
    PYTHONSAFEPATH=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    SSL_CERT_FILE=/etc/ssl/certs/ca-bundle.crt \
    GIT_SSL_CAINFO=/etc/ssl/certs/ca-bundle.crt
USER 65534:65534
WORKDIR /src
HEALTHCHECK NONE

FROM scratch AS proxy
COPY --from=closure /image/ /
COPY service/nix/squid.conf /etc/squid/squid.conf
ENV PATH=/bin
USER 65534:65534
ENTRYPOINT ["squid", "-N", "-f", "/etc/squid/squid.conf"]
