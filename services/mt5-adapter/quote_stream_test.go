package main

import (
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/voorz/mtapi"
)

func TestQuoteStreamSubscriberKeepsLatestQuoteWhenBufferIsFull(t *testing.T) {
	subscriber := &quoteStreamSubscriber{
		events: make(chan mtapi.Quote, 1),
	}

	first := mtapi.Quote{Symbol: "EURUSD", Bid: 1.1}
	latest := mtapi.Quote{Symbol: "EURUSD", Bid: 1.2}
	subscriber.offer(first)
	subscriber.offer(latest)

	select {
	case got := <-subscriber.events:
		if got.Bid != latest.Bid {
			t.Fatalf("latest bid = %v, want %v", got.Bid, latest.Bid)
		}
	default:
		t.Fatal("expected the latest quote to be buffered")
	}
}

func TestQuoteStreamHubFiltersSymbolsAndRemovesSubscribers(t *testing.T) {
	hub := newQuoteStreamHub()
	client := &mtapi.Client{}
	subscriber := &quoteStreamSubscriber{
		symbols: map[string]struct{}{"EURUSD": {}},
		events:  make(chan mtapi.Quote, 1),
	}

	hub.mu.Lock()
	hub.clients[client] = &quoteStreamClient{
		subscribers: map[*quoteStreamSubscriber]struct{}{subscriber: {}},
		symbols:     map[string]struct{}{"EURUSD": {}},
	}
	subscriber.client = client
	hub.mu.Unlock()

	hub.publish(client, mtapi.Quote{Symbol: "GBPUSD", Bid: 1.2})
	select {
	case got := <-subscriber.events:
		t.Fatalf("received an unsubscribed symbol: %+v", got)
	default:
	}

	hub.publish(client, mtapi.Quote{Symbol: "EURUSD", Bid: 1.1, Time: time.Now()})
	select {
	case got := <-subscriber.events:
		if got.Symbol != "EURUSD" {
			t.Fatalf("symbol = %s, want EURUSD", got.Symbol)
		}
	default:
		t.Fatal("expected subscribed quote to be delivered")
	}

	hub.remove(subscriber)
	if subscriber.client != nil {
		t.Fatal("subscriber should be detached after removal")
	}
}

func TestQuoteStreamResponseIncludesPositionProfitUpdates(t *testing.T) {
	response := quoteStreamResponse{
		quoteResponse: quoteResponse{
			Symbol: "EURUSD",
			Bid:    1.1,
			Ask:    1.2,
		},
		Positions: []positionProfitResponse{
			{Ticket: 12345, Profit: 12.5},
		},
	}

	result := httptest.NewRecorder()
	if err := writeQuoteStreamEvent(result, "quote", response); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(result.Body.String(), `"positions":[{"ticket":12345,"profit":12.5}]`) {
		t.Fatalf("event does not include position P&L: %s", result.Body.String())
	}
}

func TestQuoteResponsesSkipZeroOrInvertedPrices(t *testing.T) {
	quotes := map[string]mtapi.Quote{
		"EURUSD": {Symbol: "EURUSD", Bid: 1.1, Ask: 1.2},
		"GBPUSD": {Symbol: "GBPUSD", Bid: 0, Ask: 1.2},
		"XAUUSD": {Symbol: "XAUUSD", Bid: 1.2, Ask: 1.1},
	}
	result := quoteResponses([]string{"EURUSD", "GBPUSD", "XAUUSD"}, quotes)
	if len(result) != 1 || result[0].Symbol != "EURUSD" {
		t.Fatalf("quote responses = %+v, want only EURUSD", result)
	}
}
