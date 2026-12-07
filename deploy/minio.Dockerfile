# Upstream community Docker Hub repositories were removed in 2026.
# Build the official final security release rather than trusting an unknown mirror.
FROM golang:1.24.8-alpine AS build
ENV CGO_ENABLED=0
RUN go install github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z
FROM alpine:3.22
RUN apk add --no-cache ca-certificates && adduser -D -u 10001 minio && mkdir /data && chown minio /data
COPY --from=build /go/bin/minio /usr/local/bin/minio
USER 10001
ENTRYPOINT ["minio"]
