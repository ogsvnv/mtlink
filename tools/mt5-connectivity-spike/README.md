# MT5 connectivity spike

Read-only command-line probe for checking direct access to an MT5 broker's Web Terminal without installing or starting MetaTrader 5.

The probe uses the Go client [voorz/mtapi](https://github.com/voorz/mtapi), pinned to commit `5fa9cb411aadaeac2e5d049c11291dd76518e762` (2026-11-10).

## What it checks

1. Opens one broker session.
2. Reads account summary and the symbol directory.
3. Reads open positions and pending orders.
4. Reads deal history for the configured period.
5. Subscribes to one symbol and receives a quote.
6. Reads ten M5 candles.
7. Prints a JSON summary without account login or password.

This tool does not call trading methods. Use an investor/read-only password when the broker provides one.

## TLS verification

The probe requires `MT5_TLS_SERVER_NAME` and passes it as `tls.Config.ServerName`. It does not set `InsecureSkipVerify`; Go's standard certificate-chain and hostname verification remain enabled.

The access point certificate must be valid for the configured TLS server name and chain to a trusted CA. If verification fails, do not disable verification to make the connection work. Investigate the broker's documented TLS hostname, CA chain, or an explicitly reviewed certificate-pinning design first.

`MT5_HOST` is optional. When set, it pins the network access point in `host:port` form and bypasses automatic server resolution. It does not change the expected TLS identity.

## Run

Go 1.23 or newer is required.

```bash
export MT5_LOGIN="..."
export MT5_PASSWORD="..."
export MT5_SERVER="Broker-Demo"
export MT5_TLS_SERVER_NAME="webterminal.broker.example"
export MT5_SYMBOL="EURUSD"
# Optional:
export MT5_HOST="203.0.113.10:443"
export MT5_HISTORY_DAYS="7"

go run .
```

The values above are placeholders. Supply credentials through a local secret manager or environment variables. Never commit them or paste them into issue comments, logs, or fixtures.

## Checks

```bash
go test -race ./...
go vet ./...
```

Live broker checks must be run manually, separately from CI, against a demo account. This probe is read-only; trade lifecycle tests require a separate tool and explicit approval.
