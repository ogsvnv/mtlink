package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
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
		"",
		false,
		0,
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

func TestConnectRejectsInvalidAccountID(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodPost,
		"/v1/sessions",
		bytes.NewBufferString(`{"login":123456,"account_id":"not-a-uuid","password":"secret","server":"test-server"}`),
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

func TestTradingIsOnlyExposedThroughDedicatedEndpoint(t *testing.T) {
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

func TestTradeEndpointValidatesRequestBeforeSessionLookup(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodPost,
		"/v1/sessions/123456/trade?server=test-server",
		strings.NewReader(`{"operation":"market_buy"}`),
	)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	request.Header.Set("Content-Type", "application/json")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusBadRequest, response.Body.String())
	}
}

func TestNormalizeTradeStatus(t *testing.T) {
	tests := []struct {
		name      string
		operation string
		retcode   int
		status    string
		accepted  bool
	}{
		{
			name:      "pending order placed",
			operation: "place_pending_order",
			retcode:   mt5RetcodePlaced,
			status:    "placed",
			accepted:  true,
		},
		{
			name:      "market order filled",
			operation: "market_buy",
			retcode:   mtapi.RetcodeDone,
			status:    "filled",
			accepted:  true,
		},
		{
			name:      "partial close",
			operation: "close_position",
			retcode:   mtapi.RetcodeDonePartial,
			status:    "partially_filled",
			accepted:  true,
		},
		{
			name:      "placed retcode is not market execution",
			operation: "market_buy",
			retcode:   mt5RetcodePlaced,
			accepted:  false,
		},
	}

	for _, test := range tests {
		t.Run(test.name, func(t *testing.T) {
			status, accepted := normalizeTradeStatus(test.operation, test.retcode)
			if status != test.status || accepted != test.accepted {
				t.Fatalf("normalizeTradeStatus() = (%q, %t), want (%q, %t)", status, accepted, test.status, test.accepted)
			}
		})
	}
}

func TestServerSearchRequiresCompanyQuery(t *testing.T) {
	request := httptest.NewRequest(http.MethodGet, "/v1/servers/search", nil)
	request.Header.Set("Authorization", "Bearer test-internal-token")
	response := httptest.NewRecorder()

	testHandler().ServeHTTP(response, request)

	if response.Code != http.StatusBadRequest {
		t.Fatalf("status = %d, want %d; body: %s", response.Code, http.StatusBadRequest, response.Body.String())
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

func TestQuoteResponsesIncludeOnlyAvailableSymbols(t *testing.T) {
	now := time.Now().UTC()
	quotes := map[string]mtapi.Quote{
		"EURUSDrfd": {Symbol: "EURUSDrfd", Bid: 1.08, Ask: 1.0802, Time: now},
	}

	result := quoteResponses([]string{"EURUSDrfd", "AAPL"}, quotes)
	if len(result) != 1 {
		t.Fatalf("quote result count = %d, want 1", len(result))
	}
	if result[0].Symbol != "EURUSDrfd" || result[0].Bid != 1.08 {
		t.Fatalf("quote result = %+v", result[0])
	}
}

func TestQuoteResponsesReturnEmptyListWhenNoMarketIsOpen(t *testing.T) {
	result := quoteResponses([]string{"AAPL"}, nil)
	if len(result) != 0 {
		t.Fatalf("quote result count = %d, want 0", len(result))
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

func TestBrokerServerTimeOffsetRoundTrips(t *testing.T) {
	utc := time.Date(2026, 12, 23, 9, 0, 0, 0, time.UTC)
	serverTime := utcToBrokerServerTime(utc, 3*time.Hour)
	if got := serverTime.Format(time.RFC3339); got != "2026-12-23T12:00:00Z" {
		t.Fatalf("server time = %s, want 2026-12-23T12:00:00Z", got)
	}
	if got := brokerServerTimeToUTC(serverTime, 3*time.Hour); !got.Equal(utc) {
		t.Fatalf("UTC time = %s, want %s", got, utc)
	}
}

func TestBrokerServerTimeConversionKeepsZeroTime(t *testing.T) {
	if !brokerServerTimeToUTC(time.Time{}, 3*time.Hour).IsZero() {
		t.Fatal("zero server time should remain zero")
	}
	if !utcToBrokerServerTime(time.Time{}, 3*time.Hour).IsZero() {
		t.Fatal("zero UTC time should remain zero")
	}
}

func TestConfiguredMT5ServerTimeOffsetDefaultsToUTC(t *testing.T) {
	t.Setenv("MT5_SERVER_TIME_OFFSET", "")
	offset, err := configuredMT5ServerTimeOffset()
	if err != nil || offset != 0 {
		t.Fatalf("offset = %s, error = %v; want 0", offset, err)
	}
}

func TestConfiguredMT5ServerTimeOffsetParsesAndBoundsValue(t *testing.T) {
	t.Setenv("MT5_SERVER_TIME_OFFSET", "3h")
	offset, err := configuredMT5ServerTimeOffset()
	if err != nil || offset != 3*time.Hour {
		t.Fatalf("offset = %s, error = %v; want 3h", offset, err)
	}
	t.Setenv("MT5_SERVER_TIME_OFFSET", "15h")
	if _, err := configuredMT5ServerTimeOffset(); err == nil {
		t.Fatal("expected out-of-range offset to fail")
	}
}

func TestConnectRequestSupportsPerServerSettings(t *testing.T) {
	var request connectRequest
	err := json.Unmarshal([]byte(`{
		"login": 123456,
		"password": "secret",
		"server": "Broker-Demo",
		"profile_key": "broker-a",
		"ws_host": "trade.example.com",
		"tls_server_name": "trade.example.com",
		"server_time_offset_seconds": 10800
	}`), &request)
	if err != nil {
		t.Fatal(err)
	}
	if request.WSHost == nil || *request.WSHost != "trade.example.com" {
		t.Fatalf("ws_host = %v", request.WSHost)
	}
	if request.TLSServerName == nil || *request.TLSServerName != "trade.example.com" {
		t.Fatalf("tls_server_name = %v", request.TLSServerName)
	}
	if request.ServerTimeOffsetSeconds == nil || *request.ServerTimeOffsetSeconds != 10800 {
		t.Fatalf("server_time_offset_seconds = %v", request.ServerTimeOffsetSeconds)
	}
}

func TestSessionKeyNamespacesSameServerAcrossBrokers(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodGet,
		"/v1/sessions/123456/status?server=Demo&profile_key=broker-a",
		nil,
	)
	request.SetPathValue("login", "123456")
	response := httptest.NewRecorder()

	key, ok := sessionKey(response, request)
	if !ok {
		t.Fatal("sessionKey() returned false")
	}
	if key.Server != "broker-a::Demo" {
		t.Fatalf("server key = %q, want broker-a::Demo", key.Server)
	}

	plainRequest := httptest.NewRequest(
		http.MethodGet,
		"/v1/sessions/123456/status?server=Demo",
		nil,
	)
	plainRequest.SetPathValue("login", "123456")
	plainKey, ok := sessionKey(httptest.NewRecorder(), plainRequest)
	if !ok || plainKey.Server != "Demo" {
		t.Fatalf("legacy server key = %+v, ok = %v", plainKey, ok)
	}
}

func TestProfilePoolsAreIsolatedForTheSameServerName(t *testing.T) {
	defaultPool := workers.NewPool()
	server := newAPIServer(
		defaultPool,
		mtapi.NewDirectoryCache(time.Hour),
		"",
		"",
		false,
		0,
	)
	defer server.stopAll()

	first := server.profilePool("broker-a", true)
	second := server.profilePool("broker-b", true)
	if first == second {
		t.Fatal("different broker profiles must use different pools")
	}
	if first == defaultPool || second == defaultPool {
		t.Fatal("profile pools must not share the legacy default pool")
	}
	if got := server.profilePool("broker-a", false); got != first {
		t.Fatal("a profile must reuse its existing pool")
	}
	if got := server.profilePool("", true); got != defaultPool {
		t.Fatal("requests without a profile must use the default pool")
	}
}

func TestRequestWorkerKeyKeepsTheOriginalMT5ServerName(t *testing.T) {
	request := httptest.NewRequest(
		http.MethodGet,
		"/v1/sessions/123456/status?server=Demo&profile_key=broker-a",
		nil,
	)
	key := workers.Key{Login: 123456, Server: "broker-a::Demo"}
	workerKey := requestWorkerKey(request, key)

	if workerKey.Login != 123456 || workerKey.Server != "Demo" {
		t.Fatalf("worker key = %+v, want login 123456 and server Demo", workerKey)
	}
}

func TestSessionTimeOffsetsAreIsolatedByBrokerServer(t *testing.T) {
	server := &apiServer{
		serverTimeOffset: 0,
		sessionOffsets:   make(map[workers.Key]time.Duration),
	}
	first := workers.Key{Login: 1001, Server: "Broker-A"}
	second := workers.Key{Login: 1002, Server: "Broker-B"}
	server.setSessionTimeOffset(first, 3*time.Hour)
	server.setSessionTimeOffset(second, -5*time.Hour)

	if got := server.sessionTimeOffset(first); got != 3*time.Hour {
		t.Fatalf("first offset = %s, want 3h", got)
	}
	if got := server.sessionTimeOffset(second); got != -5*time.Hour {
		t.Fatalf("second offset = %s, want -5h", got)
	}
	server.forgetSessionTimeOffset(first)
	if got := server.sessionTimeOffset(first); got != 0 {
		t.Fatalf("forgotten offset = %s, want default 0", got)
	}
}

func TestNormalizeTradeComment(t *testing.T) {
	if got := normalizeTradeComment("  manual entry  "); got != "manual entry" {
		t.Fatalf("normalized comment = %q", got)
	}
	long := strings.Repeat("т", 40)
	if got := normalizeTradeComment(long); len([]rune(got)) != 31 {
		t.Fatalf("comment rune count = %d, want 31", len([]rune(got)))
	}
}
