package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"

	"github.com/voorz/mtapi"
)

func TestJournalDispatcherForwardsOrderAndDealEvents(t *testing.T) {
	type requestPayload struct {
		Events []journalEventPayload `json:"events"`
	}
	received := make(chan requestPayload, 2)
	authorization := make(chan string, 2)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/v1/internal/accounts/123e4567-e89b-12d3-a456-426614174000/journal-events/" {
			t.Errorf("unexpected path: %s", r.URL.Path)
		}
		authorization <- r.Header.Get("Authorization")
		var payload requestPayload
		if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
			t.Errorf("decode request: %v", err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		received <- payload
		w.WriteHeader(http.StatusAccepted)
	}))
	defer server.Close()

	dispatcher := newJournalDispatcher(server.URL, "journal-test-token")
	if dispatcher == nil {
		t.Fatal("expected journal dispatcher")
	}
	defer dispatcher.Close()

	dispatcher.EnqueueTrade(
		"123e4567-e89b-12d3-a456-426614174000",
		158040,
		"GerchikCo-MT5",
		mtapi.TradeEvent{
			Retcode:     mtapi.RetcodeDone,
			Deal:        28087080,
			Order:       34609297,
			Position:    34609297,
			Volume:      100,
			Price:       38.761,
			Symbol:      "XAGEUR",
			Type:        mtapi.TypeBuy,
			TradeAction: mtapi.TradeActionMarket,
		},
	)

	codes := make(map[string]bool)
	for range 2 {
		select {
		case payload := <-received:
			if len(payload.Events) != 1 {
				t.Fatalf("event count = %d, want 1", len(payload.Events))
			}
			event := payload.Events[0]
			codes[event.Code] = true
			if event.Metadata["symbol"] != "XAGEUR" || event.Metadata["login"] != float64(158040) {
				t.Fatalf("unexpected metadata: %#v", event.Metadata)
			}
			if !isUUID("123e4567-e89b-12d3-a456-426614174000") {
				t.Fatal("valid UUID rejected")
			}
		case <-time.After(2 * time.Second):
			t.Fatal("timed out waiting for journal delivery")
		}
	}
	if !codes["mt5.order.opened"] || !codes["mt5.deal.executed"] {
		t.Fatalf("unexpected event codes: %#v", codes)
	}
	for range 2 {
		select {
		case value := <-authorization:
			if value != "Bearer journal-test-token" {
				t.Fatalf("authorization = %q", value)
			}
		case <-time.After(time.Second):
			t.Fatal("missing authorization header")
		}
	}
}

func TestJournalDispatcherForwardsReconnectEvents(t *testing.T) {
	received := make(chan journalEventPayload, 1)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var payload journalBatchRequest
		if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
			t.Errorf("decode request: %v", err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		if len(payload.Events) == 1 {
			received <- payload.Events[0]
		}
		w.WriteHeader(http.StatusAccepted)
	}))
	defer server.Close()

	dispatcher := newJournalDispatcher(server.URL, "journal-test-token")
	if dispatcher == nil {
		t.Fatal("expected journal dispatcher")
	}
	defer dispatcher.Close()

	dispatcher.EnqueueReconnect(
		"123e4567-e89b-12d3-a456-426614174000",
		158040,
		"GerchikCo-MT5",
		2,
	)

	select {
	case event := <-received:
		if event.Code != "mt5.session.reconnected" || event.Subsystem != "network" {
			t.Fatalf("unexpected reconnect event: %+v", event)
		}
		if event.Metadata["reconnects"] != float64(2) {
			t.Fatalf("reconnect count = %#v", event.Metadata["reconnects"])
		}
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for reconnect event")
	}
}

func TestJournalDispatcherDoesNotReportPositionCloseAsNewOrder(t *testing.T) {
	received := make(chan journalEventPayload, 2)
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var payload journalBatchRequest
		if err := json.NewDecoder(r.Body).Decode(&payload); err != nil {
			t.Errorf("decode request: %v", err)
			w.WriteHeader(http.StatusBadRequest)
			return
		}
		if len(payload.Events) == 1 {
			received <- payload.Events[0]
		}
		w.WriteHeader(http.StatusAccepted)
	}))
	defer server.Close()

	dispatcher := newJournalDispatcher(server.URL, "journal-test-token")
	if dispatcher == nil {
		t.Fatal("expected journal dispatcher")
	}
	defer dispatcher.Close()

	dispatcher.EnqueueTrade(
		"123e4567-e89b-12d3-a456-426614174000",
		158040,
		"GerchikCo-MT5",
		mtapi.TradeEvent{
			Retcode:       mtapi.RetcodeDone,
			Deal:          28087095,
			Order:         34609318,
			Position:      34609297,
			TradePosition: 34609297,
			Volume:        100,
			Price:         38.717,
			Symbol:        "XAGEUR",
			Type:          mtapi.TypeSell,
			TradeAction:   mtapi.TradeActionMarket,
		},
	)

	select {
	case event := <-received:
		if event.Code != "mt5.deal.executed" {
			t.Fatalf("close event code = %q, want mt5.deal.executed", event.Code)
		}
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for close event")
	}
	select {
	case event := <-received:
		t.Fatalf("position close unexpectedly created another event: %+v", event)
	case <-time.After(100 * time.Millisecond):
	}
}
