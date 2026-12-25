package main

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/voorz/mtapi"
	"github.com/voorz/mtapi/workers"
)

const positionSnapshotPollInterval = 5 * time.Second

type quoteStreamSubscriber struct {
	client  *mtapi.Client
	symbols map[string]struct{}
	events  chan mtapi.Quote
}

type quoteStreamClient struct {
	subscribeMu sync.Mutex
	subscribers map[*quoteStreamSubscriber]struct{}
	symbols     map[string]struct{}
}

type quoteStreamHub struct {
	mu      sync.Mutex
	clients map[*mtapi.Client]*quoteStreamClient
}

type positionProfitResponse struct {
	Ticket int64   `json:"ticket"`
	Profit float64 `json:"profit"`
}

type quoteStreamResponse struct {
	quoteResponse
	ServerTimeOffsetSeconds int64                    `json:"server_time_offset_seconds"`
	Positions               []positionProfitResponse `json:"positions,omitempty"`
}

func newQuoteStreamHub() *quoteStreamHub {
	return &quoteStreamHub{clients: make(map[*mtapi.Client]*quoteStreamClient)}
}

func (h *quoteStreamHub) subscribe(
	ctx context.Context,
	subscriber *quoteStreamSubscriber,
	client *mtapi.Client,
) error {
	h.remove(subscriber)
	for {
		select {
		case <-subscriber.events:
		default:
			goto drained
		}
	}

drained:
	h.mu.Lock()
	state := h.clients[client]
	if state == nil {
		state = &quoteStreamClient{
			subscribers: make(map[*quoteStreamSubscriber]struct{}),
			symbols:     make(map[string]struct{}),
		}
		h.clients[client] = state
		client.OnQuote(func(quote mtapi.Quote) {
			h.publish(client, quote)
		})
	}
	state.subscribers[subscriber] = struct{}{}
	subscriber.client = client
	symbols := make([]string, 0, len(subscriber.symbols))
	for symbol := range subscriber.symbols {
		symbols = append(symbols, symbol)
	}
	h.mu.Unlock()

	state.subscribeMu.Lock()
	newSymbols := make([]string, 0, len(symbols))
	for _, symbol := range symbols {
		if _, exists := state.symbols[symbol]; !exists {
			newSymbols = append(newSymbols, symbol)
		}
	}
	if len(newSymbols) > 0 {
		if err := client.Subscribe(ctx, newSymbols...); err != nil {
			state.subscribeMu.Unlock()
			h.remove(subscriber)
			return err
		}
		for _, symbol := range newSymbols {
			state.symbols[symbol] = struct{}{}
		}
	}
	state.subscribeMu.Unlock()

	for _, symbol := range symbols {
		if quote, ok := client.Quote(symbol); ok {
			subscriber.offer(quote)
		}
	}
	return nil
}

func (h *quoteStreamHub) remove(subscriber *quoteStreamSubscriber) {
	h.mu.Lock()
	defer h.mu.Unlock()

	client := subscriber.client
	if client == nil {
		return
	}
	state := h.clients[client]
	subscriber.client = nil
	if state == nil {
		return
	}
	delete(state.subscribers, subscriber)
	if len(state.subscribers) == 0 {
		client.OnQuote(nil)
		delete(h.clients, client)
	}
}

func (h *quoteStreamHub) addSymbols(subscriber *quoteStreamSubscriber, symbols ...string) {
	h.mu.Lock()
	defer h.mu.Unlock()
	for _, symbol := range symbols {
		if symbol != "" {
			subscriber.symbols[symbol] = struct{}{}
		}
	}
}

func (h *quoteStreamHub) publish(client *mtapi.Client, quote mtapi.Quote) {
	h.mu.Lock()
	state := h.clients[client]
	if state == nil {
		h.mu.Unlock()
		return
	}
	for subscriber := range state.subscribers {
		if subscriber.client == client {
			if _, subscribed := subscriber.symbols[quote.Symbol]; subscribed {
				subscriber.offer(quote)
			}
		}
	}
	h.mu.Unlock()
}

func (subscriber *quoteStreamSubscriber) offer(quote mtapi.Quote) {
	select {
	case subscriber.events <- quote:
		return
	default:
	}
	select {
	case <-subscriber.events:
	default:
	}
	select {
	case subscriber.events <- quote:
	default:
	}
}

func (s *apiServer) quoteStream(w http.ResponseWriter, r *http.Request) {
	symbols, ok := parseQuoteStreamSymbols(w, r)
	if !ok {
		return
	}
	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	client, ok := s.client(w, worker)
	if !ok {
		return
	}

	positions, loaded := client.CachedPositions()
	if !loaded {
		ctx, cancel := context.WithTimeout(r.Context(), requestTimeout)
		positions, _ = worker.Positions(ctx)
		cancel()
		if current := worker.Client(); current != nil {
			client = current
		}
	}

	subscriber := &quoteStreamSubscriber{
		symbols: quoteStreamSymbolSet(symbols, positions),
		events:  make(chan mtapi.Quote, 64),
	}
	positionChanges := make(chan struct{}, 1)

	ctx, cancel := context.WithTimeout(r.Context(), requestTimeout)
	err := s.quoteHub.subscribe(ctx, subscriber, client)
	cancel()
	if err != nil {
		writeBrokerError(w, err)
		return
	}
	defer s.quoteHub.remove(subscriber)

	controller := http.NewResponseController(w)
	_ = controller.SetWriteDeadline(time.Time{})
	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache, no-transform")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")

	flusher, ok := w.(http.Flusher)
	if !ok {
		writeError(w, http.StatusInternalServerError, "stream_unsupported", "streaming is not supported")
		return
	}
	if err := writeQuoteStreamEvent(w, "status", map[string]string{"status": "connected"}); err != nil {
		return
	}
	flusher.Flush()

	ticker := time.NewTicker(time.Second)
	defer ticker.Stop()
	currentClient := client
	lastStatus := "connected"
	go s.pollPositionSnapshots(r.Context(), worker, subscriber, positions, positionChanges)

	for {
		select {
		case <-r.Context().Done():
			return
		case <-positionChanges:
			if err := writeQuoteStreamEvent(w, "positions", map[string]bool{"changed": true}); err != nil {
				return
			}
			flusher.Flush()
		case quote := <-subscriber.events:
			if quote.Bid <= 0 || quote.Ask <= 0 || quote.Ask < quote.Bid {
				continue
			}
			response := quoteStreamResponse{
				quoteResponse: quoteResponse{
					Symbol: quote.Symbol,
					Bid:    quote.Bid,
					Ask:    quote.Ask,
					Time:   quote.Time.UTC(),
				},
				ServerTimeOffsetSeconds: int64(
					s.sessionTimeOffset(scopedSessionKey(r, worker)).Seconds(),
				),
			}
			for _, update := range currentClient.PositionProfits(quote) {
				response.Positions = append(response.Positions, positionProfitResponse{
					Ticket: update.Ticket,
					Profit: update.Profit,
				})
			}
			if err := writeQuoteStreamEvent(w, "quote", response); err != nil {
				return
			}
			flusher.Flush()
		case <-ticker.C:
			nextClient := worker.Client()
			status := worker.Status()
			if nextClient == nil || status.State != workers.StateConnected {
				if lastStatus != "reconnecting" {
					if err := writeQuoteStreamEvent(
						w,
						"status",
						map[string]string{"status": "reconnecting"},
					); err != nil {
						return
					}
					flusher.Flush()
					lastStatus = "reconnecting"
				}
				continue
			}
			if nextClient != currentClient {
				ctx, cancel := context.WithTimeout(r.Context(), requestTimeout)
				err := s.quoteHub.subscribe(ctx, subscriber, nextClient)
				cancel()
				if err != nil {
					continue
				}
				currentClient = nextClient
			}
			if lastStatus != "connected" {
				if err := writeQuoteStreamEvent(
					w,
					"status",
					map[string]string{"status": "connected"},
				); err != nil {
					return
				}
				flusher.Flush()
				lastStatus = "connected"
			}
			if _, err := fmt.Fprint(w, ": keepalive\n\n"); err != nil {
				return
			}
			flusher.Flush()
		}
	}
}

func (s *apiServer) pollPositionSnapshots(
	ctx context.Context,
	worker *workers.Worker,
	subscriber *quoteStreamSubscriber,
	initial []mtapi.Position,
	changes chan<- struct{},
) {
	ticker := time.NewTicker(positionSnapshotPollInterval)
	defer ticker.Stop()

	previous := initial
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			requestCtx, cancel := context.WithTimeout(ctx, requestTimeout)
			positions, err := worker.Positions(requestCtx)
			cancel()
			if err != nil || !positionSnapshotChanged(previous, positions) {
				continue
			}

			positionSymbols := make([]string, 0, len(positions))
			for _, position := range positions {
				positionSymbols = append(positionSymbols, position.Symbol)
			}
			s.quoteHub.addSymbols(subscriber, positionSymbols...)
			if client := worker.Client(); client != nil {
				requestCtx, cancel = context.WithTimeout(ctx, requestTimeout)
				err = s.quoteHub.subscribe(requestCtx, subscriber, client)
				cancel()
				if err != nil {
					continue
				}
			}

			previous = positions
			select {
			case changes <- struct{}{}:
			default:
			}
		}
	}
}

func positionSnapshotChanged(previous, current []mtapi.Position) bool {
	if len(previous) != len(current) {
		return true
	}
	tickets := make(map[int64]struct{}, len(previous))
	for _, position := range previous {
		tickets[position.Ticket] = struct{}{}
	}
	for _, position := range current {
		if _, exists := tickets[position.Ticket]; !exists {
			return true
		}
	}
	return false
}

func quoteStreamSymbolSet(watchSymbols []string, positions []mtapi.Position) map[string]struct{} {
	symbols := make(map[string]struct{}, len(watchSymbols)+len(positions))
	for _, symbol := range watchSymbols {
		if symbol != "" {
			symbols[symbol] = struct{}{}
		}
	}
	for _, position := range positions {
		if position.Symbol != "" {
			symbols[position.Symbol] = struct{}{}
		}
	}
	return symbols
}

func parseQuoteStreamSymbols(w http.ResponseWriter, r *http.Request) ([]string, bool) {
	raw := strings.TrimSpace(r.URL.Query().Get("symbols"))
	if raw == "" {
		writeError(w, http.StatusBadRequest, "missing_symbols", "symbols query parameter is required")
		return nil, false
	}
	symbols := strings.Split(raw, ",")
	if len(symbols) > 100 {
		writeError(w, http.StatusBadRequest, "too_many_symbols", "at most 100 symbols may be requested")
		return nil, false
	}
	seen := make(map[string]struct{}, len(symbols))
	for i, symbol := range symbols {
		symbol = strings.TrimSpace(symbol)
		if symbol == "" || len(symbol) > 32 {
			writeError(w, http.StatusBadRequest, "invalid_symbols", "each symbol must contain 1 to 32 characters")
			return nil, false
		}
		if _, exists := seen[symbol]; exists {
			writeError(w, http.StatusBadRequest, "duplicate_symbols", "symbols must be unique")
			return nil, false
		}
		seen[symbol] = struct{}{}
		symbols[i] = symbol
	}
	return symbols, true
}

func writeQuoteStreamEvent(w http.ResponseWriter, event string, payload any) error {
	encoded, err := json.Marshal(payload)
	if err != nil {
		return err
	}
	_, err = fmt.Fprintf(w, "event: %s\ndata: %s\n\n", event, encoded)
	return err
}
