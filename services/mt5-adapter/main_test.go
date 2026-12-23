package main

import (
	"bytes"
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
