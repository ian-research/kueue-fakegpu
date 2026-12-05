FROM registry.access.redhat.com/ubi9/go-toolset:1.25@sha256:0706c592277dc4ea08b4ee7859d9e6ba978fed4dde78278624bf7bee91eddc10 AS build
USER 0
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY cmd/ cmd/
COPY pkg/ pkg/
RUN CGO_ENABLED=1 go test ./... -run '^TestShowroom' && \
    CGO_ENABLED=1 GOOS=linux go build -trimpath -o /booking-backend ./cmd/backend

FROM quay.io/eformat/gpu-booking-plugin@sha256:ad52d06eff0b0e3c636d91062c2ef503c13ab43d0ab5c1e1e3117030ae6754d0
COPY --from=build --chown=1001:0 /booking-backend /app/backend
