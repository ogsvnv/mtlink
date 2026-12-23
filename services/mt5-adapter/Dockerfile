FROM golang:1.23-alpine AS build

WORKDIR /src

COPY . .
RUN go mod tidy \
    && go mod verify \
    && go test ./... \
    && go vet ./... \
    && CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /out/mt5-adapter .

FROM alpine:3.21

RUN apk add --no-cache ca-certificates \
    && addgroup -S -g 10001 adapter \
    && adduser -S -D -H -u 10001 -G adapter adapter

COPY --from=build /out/mt5-adapter /mt5-adapter

USER 10001:10001
EXPOSE 8081

ENTRYPOINT ["/mt5-adapter"]
