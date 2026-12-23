package workers

import (
	"context"
	"testing"
	"time"

	"github.com/voorz/mtapi"
)

type callbackSession struct {
	tradeHandler     func(mtapi.TradeEvent)
	reconnectHandler func()
}

func (s *callbackSession) Account(context.Context) (mtapi.Account, error) {
	return mtapi.Account{}, nil
}

func (s *callbackSession) Positions(context.Context) ([]mtapi.Position, error) {
	return nil, nil
}

func (s *callbackSession) Orders(context.Context) ([]mtapi.Order, error) {
	return nil, nil
}

func (s *callbackSession) Deals(context.Context, time.Time, time.Time) ([]mtapi.Deal, error) {
	return nil, nil
}

func (s *callbackSession) OnReconnect(fn func()) {
	s.reconnectHandler = fn
}

func (s *callbackSession) OnTrade(fn func(mtapi.TradeEvent)) {
	s.tradeHandler = fn
}

func (s *callbackSession) Close() error {
	return nil
}

func TestWorkerRegistersTradeAndReconnectObservers(t *testing.T) {
	current := &callbackSession{}
	worker := &Worker{
		client:  current,
		state:   StateConnected,
		changed: make(chan struct{}),
	}

	tradeCalled := false
	worker.OnTrade(func(event mtapi.TradeEvent) {
		tradeCalled = event.Deal == 12
	})
	if current.tradeHandler == nil {
		t.Fatal("trade handler was not attached to the current session")
	}
	current.tradeHandler(mtapi.TradeEvent{Deal: 12})
	if !tradeCalled {
		t.Fatal("trade callback did not reach the worker observer")
	}

	reconnectCalled := false
	worker.OnReconnect(func() {
		reconnectCalled = true
	})
	worker.onReconnect()
	if !reconnectCalled {
		t.Fatal("reconnect callback did not reach the worker observer")
	}
	if worker.Status().Reconnects != 1 {
		t.Fatalf("reconnect count = %d, want 1", worker.Status().Reconnects)
	}
}
