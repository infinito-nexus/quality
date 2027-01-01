# Image scan

`quality image <ref|archive|dir>... [--json]` scans container images with Trivy and osv-scanner, offline, on the bundle of `quality db update` ([requirement 010](../requirements/scan/010-image-vulnerability-scan.md)). It writes one `security.vulnerable-image` finding per vulnerable package and image, in the schema of `quality check --json` plus `package`, `installed`, `fixed`, `vulnerabilities`, `engines` and `message`, and exits 1 when an image has a finding or stays unscanned.

- **Local only**: quality never pulls. A reference is exported from the local Docker daemon with `docker save`, once per image id; a `docker save` tar or an OCI layout directory is read as it is; for osv-scanner, which reads only the `docker save` form, the layout goes into a tar with a `manifest.json` naming its first image. A reference the daemon does not hold is listed as unscanned with the reason `not local`, as is an image an engine could not read, with the engine's first error line.
- **Bundle**: `quality db update` fetches Trivy's vulnerability and Java databases, from `mirror.gcr.io` first and from `ghcr.io` when that place does not serve them, which it says on stderr, and the osv-scanner databases of every ecosystem in `rules/tools.yml`, the Debian, Alpine and Ubuntu packages included; an image with JAR files stays unscanned on a bundle without the Java database or without the Maven ecosystem, so run `quality db update` once after an upgrade that adds one of them.
- **Pull limits stay with the caller**: pull the images first, through a registry mirror or a pull-through cache, so a scan of many images costs no registry quota.

```sh
docker pull mirror.example/library/nginx:1.27
quality image mirror.example/library/nginx:1.27 ./build/app.tar --json > images.json
quality image report images.json ci-images.json
```

`quality image report <json>... [--json]` reduces such reports to one row per image, keyed by the last path segment and the tag, so `registry.example/x/nginx:1.27` and `mirror.example/nginx:1.27` join. A row shows the image, tag, its distinct ids per severity (`C`, `H`, `M`, `L`, `?`), the ids with a fixed-in version over all ids with the two packages that fix the most and their highest fixed-in version, the ids without a fix and the engines; unscanned images follow in their own list. It proposes no fix: bumping, rebuilding and suppressing stay with the caller.
