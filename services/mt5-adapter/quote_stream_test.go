package main

import (
	"fmt"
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

func TestPositionSnapshotChangedDetectsOpenedAndClosedPositions(t *testing.T) {
	previous := []mtapi.Position{
		{Ticket: 101, Symbol: "EURUSD"},
		{Ticket: 202, Symbol: "GBPUSD"},
	}
	same := []mtapi.Position{
		{Ticket: 202, Symbol: "GBPUSD"},
		{Ticket: 101, Symbol: "EURUSD"},
	}
	opened := append(same, mtapi.Position{Ticket: 303, Symbol: "XAUUSD"})
	closed := []mtapi.Position{{Ticket: 101, Symbol: "EURUSD"}}

	if positionSnapshotChanged(previous, same) {
		t.Fatal("reordered unchanged positions must not trigger an update")
	}
	if !positionSnapshotChanged(previous, opened) {
		t.Fatal("opening a position must trigger an update")
	}
	if !positionSnapshotChanged(previous, closed) {
		t.Fatal("closing a position must trigger an update")
	}
	if !positionSnapshotChanged(nil, previous) {
		t.Fatal("initial snapshot must trigger an update")
	}
	if positionSnapshotChanged(nil, nil) {
		t.Fatal("two empty snapshots must be equal")
	}
}

func TestQuoteStreamKeepsMarketWatchAndOverflowPositionSymbols(t *testing.T) {
	watchSymbols := make([]string, 100)
	for index := range watchSymbols {
		watchSymbols[index] = fmt.Sprintf("WATCH%03d", index)
	}
	positions := []mtapi.Position{
		{Symbol: "POSITION_ONLY_A"},
		{Symbol: "POSITION_ONLY_B"},
		{Symbol: "WATCH000"},
	}

	symbols := quoteStreamSymbolSet(watchSymbols, positions)
	if len(symbols) != 102 {
		t.Fatalf("subscription symbol count = %d, want 102", len(symbols))
	}
	for _, symbol := range watchSymbols {
		if _, exists := symbols[symbol]; !exists {
			t.Errorf("Market Watch symbol %q was omitted", symbol)
		}
	}
	for _, symbol := range []string{"POSITION_ONLY_A", "POSITION_ONLY_B"} {
		if _, exists := symbols[symbol]; !exists {
			t.Errorf("open-position symbol %q was omitted", symbol)
		}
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
