FROM golang:1.25-bookworm@sha256:3b4a11519ad929d1e1d261a12cff056f0c85b735253d7d861346b9c6f8b36437 AS build
# RELEASE.2025-10-15T17-29-55Z
RUN CGO_ENABLED=0 go install -tags kqueue github.com/minio/minio@9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a
FROM debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e
COPY --from=build /go/bin/minio /usr/local/bin/minio
ENTRYPOINT ["minio"]
