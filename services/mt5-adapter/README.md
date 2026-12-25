# MT5 Adapter Service

Внутренний Go-сервис MT Link для работы с MT5 Web Terminal API через [`voorz/mtapi`](https://github.com/voorz/mtapi). Терминал MetaTrader 5, DLL и MQL5 не требуются.

Сервис предоставляет только read-only операции с брокерским счётом. Торговых HTTP-методов в API нет.

## Runtime

- Go 1.23.
- `github.com/voorz/mtapi` закреплён на commit `5fa9cb411aadaeac2e5d049c11291dd76518e762` (pseudo-version `v0.0.0-20261110095339-5fa9cb411aad`).
- `mtapi/workers.Pool` управляет постоянными сессиями. Django-managed sessions use a separate pool per broker profile, preserving the original MT5 server name while isolating identical server names across brokers.
- Сессии и пароли находятся только в памяти процесса. Они не сохраняются в PostgreSQL или файлах; после перезапуска сервиса подключение нужно выполнить заново.
- Third-party MIT notice: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

## Configuration

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `MT5_ADAPTER_API_TOKEN` | yes | — | Bearer token for all private API routes |
| `MTLINK_JOURNAL_URL` | no | empty | Internal Django base URL for forwarding MT5 trade and reconnect events to Journal |
| `MT5_ADAPTER_ADDR` | no | `:8081` | HTTP listen address |
| `MT5_WS_HOST` | no | empty | Legacy adapter-wide fallback; configure the endpoint per broker server in Django instead |
| `MT5_SERVER_TIME_OFFSET` | no | `0s` | Legacy adapter-wide fallback; configure server time per broker server in Django instead |
| `MT5_TLS_SERVER_NAME` | no | empty | Legacy adapter-wide fallback; configure TLS name per broker server in Django instead |
| `MT5_TLS_INSECURE_SKIP_VERIFY` | no | `false` | Explicitly disables TLS certificate and hostname verification; use only for isolated demo testing |

The service refuses to start when `MT5_ADAPTER_API_TOKEN` is shorter than 32 bytes. Generate a random secret (for example, `openssl rand -hex 32`) and keep it outside Git.

TLS certificate chain and hostname verification are enabled by default. `MT5_TLS_SERVER_NAME` supplies the expected certificate name. Use `MT5_WS_HOST` together with a verified DNS name when a broker publishes a canonical WebSocket endpoint; otherwise the adapter resolves access points through the MT5 server directory. For isolated demo testing only, `MT5_TLS_INSECURE_SKIP_VERIFY=true` explicitly disables certificate-chain and hostname verification while retaining TLS encryption. This permits man-in-the-middle attacks; do not enable it for real accounts or untrusted networks. Prefer a verified broker certificate name and normal verification whenever possible.

## Run locally

```sh
cd services/mt5-adapter
export MT5_ADAPTER_API_TOKEN="$(openssl rand -hex 32)"
go test ./...
go vet ./...
go run .
```

Health check:

```sh
curl http://127.0.0.1:8081/healthz
```

Private endpoints require:

```http
Authorization: Bearer <MT5_ADAPTER_API_TOKEN>
```

## Docker Compose

The root `compose.yaml` starts `mt5-adapter` on the default private Compose network. The service exposes port 8081 to other containers but does not publish it on the host. Django receives `MT5_ADAPTER_URL=http://mt5-adapter:8081` and the shared internal token for the next Python Gateway integration.

Set `MT5_ADAPTER_API_TOKEN` in the local `.env` file before using private API routes.

## API v1

All routes except `GET /healthz` require the Bearer token. JSON errors have the shape:

```json
{
  "error": {
    "code": "session_not_found",
    "message": "session not found"
  }
}
```

| Method | Endpoint | Description |
| --- | --- | --- |
| GET | `/healthz` | Process health; no authentication |
| GET | `/v1/status` | Adapter and in-memory session status, including safe connection diagnostics |
| POST | `/v1/sessions` | Open an MT5 session |
| GET | `/v1/sessions/{login}/status?server=...&profile_key=...` | Session status |
| DELETE | `/v1/sessions/{login}?server=...&profile_key=...` | Close a session |
| GET | `/v1/sessions/{login}/account?server=...&profile_key=...` | Account snapshot |
| GET | `/v1/sessions/{login}/symbols?server=...&profile_key=...` | Instruments |
| GET | `/v1/sessions/{login}/quotes/{symbol}?server=...&profile_key=...` | Subscribe and wait for the first quote |
| GET | `/v1/sessions/{login}/quotes?server=...&profile_key=...&symbols=EURUSD,GBPUSD` | Subscribe to up to 100 unique symbols in one request |
| GET | `/v1/sessions/{login}/positions?server=...&profile_key=...` | Open positions |
| GET | `/v1/sessions/{login}/orders?server=...&profile_key=...` | Pending orders |
| GET | `/v1/sessions/{login}/deals?server=...&profile_key=...&from=...&to=...` | Deal history; optional RFC3339 bounds |
| GET | `/v1/sessions/{login}/candles/{symbol}?server=...&profile_key=...&timeframe=M5&count=100` | Historical candles |

### Open a session

`POST /v1/sessions`:

```json
{
  "login": 12345678,
  "account_id": "<Django TradingAccount UUID>",
  "password": "<secret>",
  "server": "<broker MT5 server name>",
  "profile_key": "broker-slug"
}
```

Example:

```sh
curl -X POST http://mt5-adapter:8081/v1/sessions \
  -H "Authorization: Bearer $MT5_ADAPTER_API_TOKEN" \
  -H "Content-Type: application/json" \
  --data '{"login":12345678,"password":"<secret>","server":"<server>"}'
```

Direct adapter sessions without `profile_key` are unique by (login, server). Django-managed sessions include `account_id`, use a separate worker pool per broker profile and are unique by (profile_key, login, server). The account UUID links trade callbacks and reconnect events to the owning user's Journal. The profile key is an adapter-side namespace only; the original server name is passed unchanged to MT5. To change credentials, close the existing session first, then open it again. If the initial connection attempt fails, the adapter logs a safe diagnostic category and removes the failed worker so a later user retry starts a fresh connection.

### Read data

Use the login and the exact server name used when opening the session:

```sh
curl "http://mt5-adapter:8081/v1/sessions/12345678/account?server=<server>" \
  -H "Authorization: Bearer $MT5_ADAPTER_API_TOKEN"

curl "http://mt5-adapter:8081/v1/sessions/12345678/positions?server=<server>" \
  -H "Authorization: Bearer $MT5_ADAPTER_API_TOKEN"
```

Supported candle timeframes: `M1`, `M5`, `M15`, `M30`, `H1`, `H4`, `D1`, `W1`, `MN1`. Candle count is limited to 1–1000.

The upstream MT5 account response does not provide a reliable free-margin field; the API explicitly returns `free_margin_available: false` rather than presenting a synthetic zero as a measured value. The upstream symbol list initially provides name, ID, digits and calculation mode only. The adapter loads that directory once per session and then reads the live symbol cache, so subsequent requests do not overwrite specifications pushed after quote subscriptions. Extended symbol specification values (point, contract size and tick values) may remain zero until a quote subscription causes the server to push that symbol's specification. The directory cache is cleared when the session is explicitly disconnected. The response includes `specification_available` to make this explicit; the adapter does not infer that zero is a valid trading constraint. Symbol volume limits that are present are returned in raw protocol units with the `_raw` suffix.

The upstream pending-order parser currently exposes ticket, symbol, type, volume and price reliably; fields not decoded by the library are not included in the adapter response.
Quote subscriptions are asynchronous: a response includes only symbols for which the broker has published a quote. Instruments without a current tick (for example, outside their trading session) are omitted rather than failing the entire batch. The SSE quote stream subscribes to the requested Market Watch symbols and separately adds symbols from cached open positions, so position instruments do not consume the 100-symbol Market Watch request limit. It attaches mark-to-market P&L updates for cached open positions matching each tick; BUY positions are marked at Bid, SELL positions at Ask, and recalculation is limited to positions whose profit currency matches the account currency. The Django trading-deal synchronizer stores instrument trades; balance operations such as deposits, which have no symbol or trade volume, are not represented by the current `Deal` model.
For Django-managed sessions, the adapter receives the broker profile key, WebSocket host, TLS server name and server-time offset with each connection. The profile key selects an isolated worker pool, so brokers with identical server names do not share a session while the MT5 connection still receives the exact server name. Pass the same `profile_key` query parameter to status, data and disconnect requests. Configure settings on the matching Broker -> Servers entry in Django admin. Empty WebSocket host uses MT5 directory resolution; an empty TLS name lets the TLS dial target determine the certificate hostname. Legacy environment variables remain fallback values for direct adapter clients. Offsets are applied to history request bounds and timestamps are normalized to UTC.

## Security and limits

- The private API uses constant-time Bearer token comparison.
- Request bodies are limited to 8 KiB; unknown JSON fields and multiple JSON values are rejected.
- The service does not log request bodies, authorization headers or credentials.
- Error responses do not include stack traces or raw broker errors. Session status exposes a classified diagnostic code and a safe message (DNS, TCP, TLS, authentication, timeout or generic transport failure). Connection failures are logged with login, server and diagnostic code only; credentials and raw transport errors are never logged.
- Maximum 32 in-memory sessions.
- No host port is published by Compose. Treat the Docker network as trusted; use a protected network if the service is moved outside the host.
- Broker communication uses normal TLS verification by default. `MT5_TLS_INSECURE_SKIP_VERIFY=true` is an explicit opt-in that disables certificate verification and carries MITM risk; reserve it for isolated demo testing.
- The service never sends, modifies or cancels trades or orders.

## Tests

```sh
go mod tidy
go mod verify
go test ./...
go vet ./...
CGO_ENABLED=0 go build ./...
```

No live broker credentials or connectivity checks are used in CI.


## Journal event forwarding

When `MTLINK_JOURNAL_URL` is configured, the adapter subscribes to MT5 trade callbacks for sessions opened with an `account_id`. Order opening, deal execution and successful reconnect callbacks are queued without blocking the MT5 receive loop and forwarded to Django at `POST /api/v1/internal/accounts/{account_id}/journal-events/` using the adapter Bearer token. Failed network/5xx deliveries are retried with bounded exponential backoff; the in-memory queue is bounded and does not survive adapter process restarts. Session requests created outside Django may omit `account_id` and will not be linked to a user Journal.
