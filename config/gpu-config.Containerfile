FROM registry.access.redhat.com/ubi9/go-toolset:1.25@sha256:0706c592277dc4ea08b4ee7859d9e6ba978fed4dde78278624bf7bee91eddc10 AS build
USER 0
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY cmd/ cmd/
COPY pkg/ pkg/
RUN go test ./... && CGO_ENABLED=0 GOOS=linux go build -trimpath -o /gpu-config-backend ./cmd/backend

FROM quay.io/eformat/gpu-config-plugin@sha256:ecd5d5a396319295fca0136c01225f99ab2b509493b35d85dc82061c01cb7f45
COPY --from=build --chown=1001:0 /gpu-config-backend /app/backend
