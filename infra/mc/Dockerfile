FROM golang:1.25-bookworm@sha256:3b4a11519ad929d1e1d261a12cff056f0c85b735253d7d861346b9c6f8b36437 AS build
# MinIO Client RELEASE.2025-08-13T08-35-41Z
RUN CGO_ENABLED=0 go install github.com/minio/mc@7394ce0dd2a80935aded936b09fa12cbb3cb8096
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
COPY --from=build /go/bin/mc /usr/local/bin/mc
