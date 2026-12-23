package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/voorz/mtapi"
	"github.com/voorz/mtapi/workers"
)

func testHandler() http.Handler {
	return newHandler(
		"test-internal-token",
		workers.NewPool(),
		mtapi.NewDirectoryCache(time.Hour),
		"",
		false,
	)
}

func TestHealthcheckDoesNotRequireAuthentication(t *testing.T) {
	request := httptest.NewRequest(http.MethodGet, "/healthz", nil)
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusOK {
		t.Fatalf("status = %d, want %d", response.Code, http.StatusOK)
	}
	if !strings.Contains(response.Body.String(), `"status":"ok"`) {
		t.Fatalf("unexpected response: %s", response.Body.String())
	}
}

func TestPrivateAPIRequiresBearerToken(t *testing.T) {
	request := httptest.NewRequest(http.MethodGet, "/v1/status", nil)
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusUnauthorized {
		t.Fatalf("status = %d, want %d", response.Code, http.StatusUnauthorized)
	}
}

func TestPrivateAPIAcceptsValidBearerToken(t *testing.T) {
	request := httptest.NewRequest(http.MethodGet, "/v1/status", nil)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusOK {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusOK, response.Body.String())
	}
}

func TestMissingSessionReturnsNotFound(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodGet,
		"/v1/sessions/123456/account?server=test-server",
		nil,
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusNotFound {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusNotFound, response.Body.String())
	}
}

func TestConnectRejectsMissingCredentialsBeforeDial(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodPost,
		"/v1/sessions",
		bytes.NewBufferString(`{"login":123456,"password":"secret"}`),
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusBadRequest, response.Body.String())
	}
}

func TestConnectRejectsUnknownJSONFields(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodPost,
		"/v1/sessions",
		bytes.NewBufferString(`{"login":123456,"password":"secret","server":"test-server","unexpected":true}`),
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusBadRequest, response.Body.String())
	}
}

func TestDealsRejectsInvalidTimeRange(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodGet,
		"/v1/sessions/123456/deals?server=test-server&from=2026-12-23T12:00:00Z&to=2026-12-22T12:00:00Z",
		nil,
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusBadRequest, response.Body.String())
	}
}

func TestTradingMethodIsNotExposed(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodPost,
		"/v1/sessions/123456/positions?server=test-server",
		strings.NewReader(`{}`),
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusMethodNotAllowed {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusMethodNotAllowed, response.Body.String())
	}
}

func TestBulkQuotesRequiresSymbols(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodGet,
		"/v1/sessions/123456/quotes?server=test-server",
		nil,
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusBadRequest, response.Body.String())
	}
}

func TestBulkQuotesRejectsDuplicateSymbols(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodGet,
		"/v1/sessions/123456/quotes?server=test-server&symbols=EURUSD,EURUSD",
		nil,
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusBadRequest, response.Body.String())
	}
}

func TestBulkQuotesRejectsTooManySymbols(t *testing.T) {
	symbols := strings.TrimSuffix(strings.Repeat("EURUSD,", 101), ",")
	request := httptest.NewRequest(
		http.MethodGet,
		"/v1/sessions/123456/quotes?server=test-server&symbols="+symbols,
		nil,
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusBadRequest, response.Body.String())
	}
}

type fakeSymbolSource struct {
	directory map[string]mtapi.Symbol
	live      map[string]mtapi.Symbol
	loadCalls int
}

func (f *fakeSymbolSource) Symbols(context.Context) (map[string]mtapi.Symbol, error) {
	f.loadCalls++
	return f.directory, nil
}

func (f *fakeSymbolSource) Symbol(name string) (mtapi.Symbol, bool) {
	symbol, ok := f.live[name]
	return symbol, ok
}

func TestCachedSymbolsPreserveLiveSpecification(t *testing.T) {
	key := workers.Key{Login: 123456, Server: "test-server"}
	server := &apiServer{
		symbolCaches: make(map[workers.Key]*symbolCache),
	}
	source := &fakeSymbolSource{
		directory: map[string]mtapi.Symbol{
			"EURUSD": {Name: "EURUSD", ID: 1, Digits: 5},
		},
		live: map[string]mtapi.Symbol{
			"EURUSD": {Name: "EURUSD", ID: 1, Digits: 5},
		},
	}

	first, err := server.cachedSymbols(context.Background(), key, source)
	if err != nil {
		t.Fatalf("first cachedSymbols() error = %v", err)
	}
	if len(first) != 1 || first[0].Point != 0 {
		t.Fatalf("first symbols = %+v, want initial directory metadata", first)
	}

	source.live["EURUSD"] = mtapi.Symbol{
		Name:         "EURUSD",
		ID:           1,
		Digits:       5,
		Point:        0.00001,
		ContractSize: 100000,
	}
	second, err := server.cachedSymbols(context.Background(), key, source)
	if err != nil {
		t.Fatalf("second cachedSymbols() error = %v", err)
	}
	if source.loadCalls != 1 {
		t.Fatalf("directory loads = %d, want 1", source.loadCalls)
	}
	if len(second) != 1 || second[0].Point != 0.00001 || second[0].ContractSize != 100000 {
		t.Fatalf("second symbols = %+v, want live specification", second)
	}
}

func TestForgetSymbolsReloadsDirectoryOnNextRead(t *testing.T) {
	key := workers.Key{Login: 123456, Server: "test-server"}
	server := &apiServer{
		symbolCaches: make(map[workers.Key]*symbolCache),
	}
	source := &fakeSymbolSource{
		directory: map[string]mtapi.Symbol{
			"EURUSD": {Name: "EURUSD", ID: 1},
		},
		live: map[string]mtapi.Symbol{
			"EURUSD": {Name: "EURUSD", ID: 1},
		},
	}

	if _, err := server.cachedSymbols(context.Background(), key, source); err != nil {
		t.Fatal(err)
	}
	server.forgetSymbols(key)
	if _, err := server.cachedSymbols(context.Background(), key, source); err != nil {
		t.Fatal(err)
	}
	if source.loadCalls != 2 {
		t.Fatalf("directory loads = %d, want 2 after invalidation", source.loadCalls)
	}
}

func TestConnectionDiagnosticClassifiesFailures(t *testing.T) {
	tests := []struct {
		name string
		err  error
		want string
	}{
		{"server", mtapi.ErrServerNotFound, "server_not_found"},
		{"auth", mtapi.ErrAuth, "broker_auth_failed"},
		{"timeout", mtapi.ErrTimeout, "broker_timeout"},
		{"tls", errors.New("mtapi: connection failed: tls: failed to verify certificate"), "tls_error"},
		{"dns", errors.New("mtapi: connection failed: lookup broker: no such host"), "dns_error"},
		{"tcp", errors.New("mtapi: connection failed: dial tcp 192.0.2.1:443: connection refused"), "tcp_error"},
		{"generic", mtapi.ErrConnection, "broker_connection_failed"},
	}
	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			code, message := connectionDiagnostic(test.err)
			if code != test.want {
				t.Fatalf("code = %q, want %q", code, test.want)
			}
			if message == "" || strings.Contains(message, test.err.Error()) {
				t.Fatalf("unsafe diagnostic message: %q", message)
			}
		})
	}
}

func TestTLSConfigVerifiesCertificatesByDefault(t *testing.T) {
	config := newTLSConfig("", false)
	if config.InsecureSkipVerify {
		t.Fatal("InsecureSkipVerify = true, want false by default")
	}
	if config.MinVersion != tls.VersionTLS12 {
		t.Fatalf("MinVersion = %d, want TLS 1.2", config.MinVersion)
	}
}

func TestTLSConfigAllowsExplicitInsecureOptIn(t *testing.T) {
	config := newTLSConfig("broker.example", true)
	if !config.InsecureSkipVerify {
		t.Fatal("InsecureSkipVerify = false, want true after explicit opt-in")
	}
	if config.ServerName != "broker.example" {
		t.Fatalf("ServerName = %q, want broker.example", config.ServerName)
	}
}

func TestConfiguredMT5HostTrimsWhitespace(t *testing.T) {
	t.Setenv("MT5_WS_HOST", " trade.alfaforex.ru:443 ")
	if got := configuredMT5Host(); got != "trade.alfaforex.ru:443" {
		t.Fatalf("configuredMT5Host() = %q", got)
	}
}

func TestConfiguredMT5HostDefaultsToDirectoryResolution(t *testing.T) {
	t.Setenv("MT5_WS_HOST", "")
	if got := configuredMT5Host(); got != "" {
		t.Fatalf("configuredMT5Host() = %q, want empty", got)
	}
}
