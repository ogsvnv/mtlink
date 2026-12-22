package main

import (
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/voorz/mtapi"
)

type config struct {
	Login         uint64
	Password      string
	Server        string
	Host          string
	TLSServerName string
	Symbol        string
	HistoryDays   int
}

type accountSnapshot struct {
	Server   string  `json:"server"`
	Group    string  `json:"group"`
	Currency string  `json:"currency"`
	Balance  float64 `json:"balance"`
	Equity   float64 `json:"equity"`
	Margin   float64 `json:"margin"`
	Leverage int     `json:"leverage"`
}

type quoteSnapshot struct {
	Symbol string    `json:"symbol"`
	Bid    float64   `json:"bid"`
	Ask    float64   `json:"ask"`
	Time   time.Time `json:"time"`
}

type report struct {
	GeneratedAt  time.Time       `json:"generated_at"`
	Account      accountSnapshot `json:"account"`
	SymbolsCount int             `json:"symbols_count"`
	Positions    int             `json:"positions_count"`
	Orders       int             `json:"orders_count"`
	Deals        int             `json:"deals_count"`
	Quote        quoteSnapshot   `json:"quote"`
	CandlesCount int             `json:"candles_count"`
}

func main() {
	if err := run(); err != nil {
		fmt.Fprintf(os.Stderr, "mt5 connectivity spike: %v\n", err)
		os.Exit(1)
	}
}

func run() error {
	cfg, err := loadConfig(os.Getenv)
	if err != nil {
		return err
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	ctx, cancel := context.WithTimeout(ctx, 2*time.Minute)
	defer cancel()

	tlsConfig := &tls.Config{
		MinVersion: tls.VersionTLS12,
		ServerName: cfg.TLSServerName,
	}

	directory := mtapi.NewDirectoryCache(24 * time.Hour)
	client, err := mtapi.Dial(ctx, mtapi.Config{
		Login:         cfg.Login,
		Password:      cfg.Password,
		Server:        cfg.Server,
		Host:          cfg.Host,
		Timeout:       15 * time.Second,
		AutoReconnect: true,
		Directory:     directory,
		TLSConfig:     tlsConfig,
	})
	if err != nil {
		return fmt.Errorf("connect to broker: %w", err)
	}
	defer client.Close()

	account, err := client.Account(ctx)
	if err != nil {
		return fmt.Errorf("read account: %w", err)
	}

	symbols, err := client.Symbols(ctx)
	if err != nil {
		return fmt.Errorf("read symbols: %w", err)
	}
	if _, ok := symbols[cfg.Symbol]; !ok {
		return fmt.Errorf("symbol %q is not available on server %q", cfg.Symbol, cfg.Server)
	}

	positions, err := client.Positions(ctx)
	if err != nil {
		return fmt.Errorf("read positions: %w", err)
	}

	orders, err := client.Orders(ctx)
	if err != nil {
		return fmt.Errorf("read orders: %w", err)
	}

	now := time.Now().UTC()
	deals, err := client.Deals(ctx, now.AddDate(0, 0, -cfg.HistoryDays), now)
	if err != nil {
		return fmt.Errorf("read deal history: %w", err)
	}

	quote, err := client.SubscribeQuote(ctx, cfg.Symbol)
	if err != nil {
		return fmt.Errorf("subscribe to quote: %w", err)
	}

	candles, err := client.Candles(ctx, cfg.Symbol, mtapi.TFM5, 10)
	if err != nil {
		return fmt.Errorf("read M5 candles: %w", err)
	}

	result := report{
		GeneratedAt: now,
		Account: accountSnapshot{
			Server:   account.Server,
			Group:    account.Group,
			Currency: account.Currency,
			Balance:  account.Balance,
			Equity:   account.Equity,
			Margin:   account.Margin,
			Leverage: account.Leverage,
		},
		SymbolsCount: len(symbols),
		Positions:    len(positions),
		Orders:       len(orders),
		Deals:        len(deals),
		Quote: quoteSnapshot{
			Symbol: quote.Symbol,
			Bid:    quote.Bid,
			Ask:    quote.Ask,
			Time:   quote.Time,
		},
		CandlesCount: len(candles),
	}

	encoder := json.NewEncoder(os.Stdout)
	encoder.SetIndent("", "  ")
	if err := encoder.Encode(result); err != nil {
		return fmt.Errorf("encode report: %w", err)
	}

	return nil
}

func loadConfig(getenv func(string) string) (config, error) {
	loginValue := strings.TrimSpace(getenv("MT5_LOGIN"))
	password := getenv("MT5_PASSWORD")
	server := strings.TrimSpace(getenv("MT5_SERVER"))
	tlsServerName := strings.TrimSpace(getenv("MT5_TLS_SERVER_NAME"))
	symbol := strings.TrimSpace(getenv("MT5_SYMBOL"))

	if loginValue == "" || password == "" || server == "" || tlsServerName == "" || symbol == "" {
		return config{}, errors.New(
			"MT5_LOGIN, MT5_PASSWORD, MT5_SERVER, MT5_TLS_SERVER_NAME and MT5_SYMBOL are required",
		)
	}

	login, err := strconv.ParseUint(loginValue, 10, 64)
	if err != nil || login == 0 {
		return config{}, errors.New("MT5_LOGIN must be a positive integer")
	}

	historyDays := 7
	if value := strings.TrimSpace(getenv("MT5_HISTORY_DAYS")); value != "" {
		historyDays, err = strconv.Atoi(value)
		if err != nil || historyDays < 1 || historyDays > 90 {
			return config{}, errors.New("MT5_HISTORY_DAYS must be between 1 and 90")
		}
	}

	return config{
		Login:         login,
		Password:      password,
		Server:        server,
		Host:          strings.TrimSpace(getenv("MT5_HOST")),
		TLSServerName: tlsServerName,
		Symbol:        symbol,
		HistoryDays:   historyDays,
	}, nil
}
