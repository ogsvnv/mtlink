package main

import (
	"testing"
)

func TestLoadConfig(t *testing.T) {
	values := map[string]string{
		"MT5_LOGIN":           "2000000001",
		"MT5_PASSWORD":        "demo-secret",
		"MT5_SERVER":          "Broker-Demo",
		"MT5_TLS_SERVER_NAME": "webterminal.example.com",
		"MT5_SYMBOL":          "EURUSD",
		"MT5_HISTORY_DAYS":    "14",
		"MT5_HOST":            "203.0.113.10:443",
	}

	cfg, err := loadConfig(func(key string) string {
		return values[key]
	})
	if err != nil {
		t.Fatalf("loadConfig returned error: %v", err)
	}

	if cfg.Login != 2000000001 {
		t.Errorf("unexpected login: %d", cfg.Login)
	}
	if cfg.HistoryDays != 14 {
		t.Errorf("unexpected history days: %d", cfg.HistoryDays)
	}
	if cfg.TLSServerName != "webterminal.example.com" {
		t.Errorf("unexpected TLS server name: %q", cfg.TLSServerName)
	}
	if cfg.Host != "203.0.113.10:443" {
		t.Errorf("unexpected host: %q", cfg.Host)
	}
}

func TestLoadConfigRequiresTLSIdentity(t *testing.T) {
	values := map[string]string{
		"MT5_LOGIN":    "2000000001",
		"MT5_PASSWORD": "demo-secret",
		"MT5_SERVER":   "Broker-Demo",
		"MT5_SYMBOL":   "EURUSD",
	}

	_, err := loadConfig(func(key string) string {
		return values[key]
	})
	if err == nil {
		t.Fatal("expected missing TLS server name to be rejected")
	}
}

func TestLoadConfigRejectsInvalidLogin(t *testing.T) {
	values := map[string]string{
		"MT5_LOGIN":           "not-a-number",
		"MT5_PASSWORD":        "demo-secret",
		"MT5_SERVER":          "Broker-Demo",
		"MT5_TLS_SERVER_NAME": "webterminal.example.com",
		"MT5_SYMBOL":          "EURUSD",
	}

	_, err := loadConfig(func(key string) string {
		return values[key]
	})
	if err == nil {
		t.Fatal("expected invalid login to be rejected")
	}
}

func TestLoadConfigRejectsInvalidHistoryRange(t *testing.T) {
	values := map[string]string{
		"MT5_LOGIN":           "2000000001",
		"MT5_PASSWORD":        "demo-secret",
		"MT5_SERVER":          "Broker-Demo",
		"MT5_TLS_SERVER_NAME": "webterminal.example.com",
		"MT5_SYMBOL":          "EURUSD",
		"MT5_HISTORY_DAYS":    "365",
	}

	_, err := loadConfig(func(key string) string {
		return values[key]
	})
	if err == nil {
		t.Fatal("expected out-of-range history days to be rejected")
	}
}
