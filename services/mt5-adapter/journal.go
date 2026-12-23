package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"github.com/voorz/mtapi"
)

const (
	journalQueueSize         = 1024
	journalHTTPTimeout       = 5 * time.Second
	journalInitialRetryDelay = time.Second
	journalMaxRetryDelay     = 30 * time.Second
)

type journalEventPayload struct {
	SourceEventID string         `json:"source_event_id"`
	OccurredAt    time.Time      `json:"occurred_at"`
	Level         string         `json:"level"`
	Subsystem     string         `json:"subsystem"`
	SourceRef     string         `json:"source_ref,omitempty"`
	Code          string         `json:"code"`
	Message       string         `json:"message"`
	CorrelationID string         `json:"correlation_id,omitempty"`
	Metadata      map[string]any `json:"metadata,omitempty"`
}

type journalBatchRequest struct {
	Events []journalEventPayload `json:"events"`
}

type journalDelivery struct {
	AccountID string
	Event     journalEventPayload
}

type journalDispatcher struct {
	endpoint string
	token    string
	client   *http.Client
	queue    chan journalDelivery
	ctx      context.Context
	cancel   context.CancelFunc
	wg       sync.WaitGroup
}

func newJournalDispatcher(endpoint, token string) *journalDispatcher {
	endpoint = strings.TrimRight(strings.TrimSpace(endpoint), "/")
	token = strings.TrimSpace(token)
	if endpoint == "" || token == "" {
		return nil
	}

	parsed, err := url.ParseRequestURI(endpoint)
	if err != nil || parsed.Host == "" || (parsed.Scheme != "http" && parsed.Scheme != "https") {
		log.Printf("MT5 journal forwarding disabled: invalid MTLINK_JOURNAL_URL")
		return nil
	}

	ctx, cancel := context.WithCancel(context.Background())
	dispatcher := &journalDispatcher{
		endpoint: endpoint,
		token:    token,
		client:   &http.Client{Timeout: journalHTTPTimeout},
		queue:    make(chan journalDelivery, journalQueueSize),
		ctx:      ctx,
		cancel:   cancel,
	}
	dispatcher.wg.Add(1)
	go dispatcher.run()
	return dispatcher
}

func (d *journalDispatcher) Close() {
	if d == nil {
		return
	}
	d.cancel()
	d.wg.Wait()
}

func (d *journalDispatcher) enqueue(accountID string, event journalEventPayload) {
	if d == nil || !isUUID(accountID) {
		return
	}

	select {
	case d.queue <- journalDelivery{AccountID: accountID, Event: event}:
	default:
		log.Printf("MT5 journal queue is full; event dropped: code=%s", event.Code)
	}
}

func (d *journalDispatcher) EnqueueTrade(
	accountID string,
	login uint64,
	server string,
	event mtapi.TradeEvent,
) {
	if d == nil {
		return
	}

	occurredAt := time.Now().UTC()
	successful := event.Retcode == mt5RetcodePlaced ||
		event.Retcode == mtapi.RetcodeDone ||
		event.Retcode == mtapi.RetcodeDonePartial
	if !successful {
		return
	}

	side := tradeSide(event.Type)
	metadata := map[string]any{
		"login":          login,
		"server":         server,
		"symbol":         event.Symbol,
		"side":           side,
		"trade_type":     event.Type,
		"trade_action":   event.TradeAction,
		"retcode":        event.Retcode,
		"order_id":       event.Order,
		"deal_id":        event.Deal,
		"position_id":    event.Position,
		"trade_position": event.TradePosition,
		"volume":         event.Volume,
		"price":          event.Price,
		"comment":        event.Comment,
	}

	opensOrder := event.TradeAction == mtapi.TradeActionInstant ||
		event.TradeAction == mtapi.TradeActionMarket ||
		event.TradeAction == mtapi.TradeActionExchange ||
		event.Retcode == mt5RetcodePlaced
	if event.Order > 0 && event.TradePosition == 0 && opensOrder {
		message := fmt.Sprintf(
			"Открыт ордер #%d: %s %s, объём %g по цене %g",
			event.Order,
			side,
			event.Symbol,
			event.Volume,
			event.Price,
		)
		d.enqueue(accountID, journalEventPayload{
			SourceEventID: journalEventID(
				"order",
				accountID,
				fmt.Sprint(login),
				server,
				fmt.Sprint(event.Order),
				fmt.Sprint(event.Deal),
				fmt.Sprint(event.Retcode),
			),
			OccurredAt:    occurredAt,
			Level:         "info",
			Subsystem:     "trade",
			SourceRef:     fmt.Sprint(event.Order),
			Code:          "mt5.order.opened",
			Message:       message,
			CorrelationID: fmt.Sprint(event.Order),
			Metadata:      metadata,
		})
	}

	if event.Deal > 0 &&
		(event.Retcode == mtapi.RetcodeDone || event.Retcode == mtapi.RetcodeDonePartial) {
		message := fmt.Sprintf(
			"Исполнена сделка #%d по ордеру #%d: %s %s, объём %g по цене %g",
			event.Deal,
			event.Order,
			side,
			event.Symbol,
			event.Volume,
			event.Price,
		)
		d.enqueue(accountID, journalEventPayload{
			SourceEventID: journalEventID(
				"deal",
				accountID,
				fmt.Sprint(login),
				server,
				fmt.Sprint(event.Deal),
			),
			OccurredAt:    occurredAt,
			Level:         "info",
			Subsystem:     "trade",
			SourceRef:     fmt.Sprint(event.Deal),
			Code:          "mt5.deal.executed",
			Message:       message,
			CorrelationID: fmt.Sprint(event.Order),
			Metadata:      metadata,
		})
	}
}

func (d *journalDispatcher) EnqueueReconnect(
	accountID string,
	login uint64,
	server string,
	reconnects int,
) {
	if d == nil {
		return
	}

	occurredAt := time.Now().UTC()
	d.enqueue(accountID, journalEventPayload{
		SourceEventID: journalEventID(
			"reconnect",
			accountID,
			fmt.Sprint(login),
			server,
			fmt.Sprint(reconnects),
			occurredAt.Format(time.RFC3339Nano),
		),
		OccurredAt: occurredAt,
		Level:      "info",
		Subsystem:  "network",
		SourceRef:  server,
		Code:       "mt5.session.reconnected",
		Message: fmt.Sprintf(
			"Соединение с MT5 восстановлено (переподключение №%d)",
			reconnects,
		),
		CorrelationID: fmt.Sprint(login),
		Metadata: map[string]any{
			"login":      login,
			"server":     server,
			"reconnects": reconnects,
		},
	})
}

func (d *journalDispatcher) run() {
	defer d.wg.Done()
	for {
		select {
		case <-d.ctx.Done():
			return
		case delivery := <-d.queue:
			d.deliver(delivery)
		}
	}
}

func (d *journalDispatcher) deliver(delivery journalDelivery) {
	body, err := json.Marshal(journalBatchRequest{
		Events: []journalEventPayload{delivery.Event},
	})
	if err != nil {
		log.Printf("MT5 journal event could not be encoded: code=%s", delivery.Event.Code)
		return
	}

	endpoint := d.endpoint + "/api/v1/internal/accounts/" +
		url.PathEscape(delivery.AccountID) + "/journal-events/"
	delay := journalInitialRetryDelay

	for attempt := 1; ; attempt++ {
		request, err := http.NewRequestWithContext(
			d.ctx,
			http.MethodPost,
			endpoint,
			strings.NewReader(string(body)),
		)
		if err != nil {
			log.Printf("MT5 journal request could not be created: code=%s", delivery.Event.Code)
			return
		}
		request.Header.Set("Authorization", "Bearer "+d.token)
		request.Header.Set("Content-Type", "application/json")
		request.Header.Set("Accept", "application/json")

		response, requestErr := d.client.Do(request)
		if requestErr == nil {
			_, _ = io.Copy(io.Discard, io.LimitReader(response.Body, 4096))
			response.Body.Close()
			if response.StatusCode >= http.StatusOK && response.StatusCode < http.StatusMultipleChoices {
				return
			}
			retryable := response.StatusCode == http.StatusTooManyRequests ||
				response.StatusCode >= http.StatusInternalServerError
			if !retryable {
				log.Printf(
					"MT5 journal rejected event: code=%s status=%d",
					delivery.Event.Code,
					response.StatusCode,
				)
				return
			}
		}

		timer := time.NewTimer(delay)
		select {
		case <-d.ctx.Done():
			timer.Stop()
			return
		case <-timer.C:
		}
		if delay < journalMaxRetryDelay {
			delay *= 2
			if delay > journalMaxRetryDelay {
				delay = journalMaxRetryDelay
			}
		}
		if attempt == 1 || attempt%10 == 0 {
			log.Printf("Retrying MT5 journal delivery: code=%s attempt=%d", delivery.Event.Code, attempt)
		}
	}
}

func journalEventID(parts ...string) string {
	sum := sha256.Sum256([]byte(strings.Join(parts, "|")))
	return "mt5:" + hex.EncodeToString(sum[:])
}

func tradeSide(tradeType int) string {
	switch tradeType {
	case mtapi.TypeBuy, mtapi.TypeBuyLimit, mtapi.TypeBuyStop, mtapi.TypeBuyStopLimit:
		return "BUY"
	case mtapi.TypeSell, mtapi.TypeSellLimit, mtapi.TypeSellStop, mtapi.TypeSellStopLimit:
		return "SELL"
	default:
		return "UNKNOWN"
	}
}

func isUUID(value string) bool {
	if len(value) != 36 {
		return false
	}
	for index, char := range value {
		switch index {
		case 8, 13, 18, 23:
			if char != '-' {
				return false
			}
		default:
			if !((char >= '0' && char <= '9') ||
				(char >= 'a' && char <= 'f') ||
				(char >= 'A' && char <= 'F')) {
				return false
			}
		}
	}
	return true
}
