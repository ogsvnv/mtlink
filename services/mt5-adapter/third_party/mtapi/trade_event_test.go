package mtapi

import (
	"encoding/binary"
	"testing"

	"github.com/voorz/mtapi/internal/wire"
)

func TestHandleTradeEventIncludesOrderContext(t *testing.T) {
	client := &Client{
		tradeEvents: make(chan TradeEvent, 1),
	}
	callbackEvents := make(chan TradeEvent, 1)
	client.OnTrade(func(event TradeEvent) {
		callbackEvents <- event
	})

	body := make([]byte, 4+wire.OpSize+128)
	op := wire.PackOp(wire.OpParams{
		TradeAction: wire.TradePending,
		Symbol:      "XAGEUR",
		Volume:      wire.LotsToVolume(100),
		TradeType:   wire.TypeBuyLimit,
		Comment:     "mtlink-test",
	})
	copy(body[4:], op)

	resultOffset := 4 + wire.OpSize
	binary.LittleEndian.PutUint32(body[resultOffset:resultOffset+4], 10008)
	binary.LittleEndian.PutUint64(body[resultOffset+12:resultOffset+20], 34609297)
	binary.LittleEndian.PutUint64(body[resultOffset+20:resultOffset+28], wire.LotsToVolume(100))
	binary.LittleEndian.PutUint64(body[resultOffset+28:resultOffset+36], 0x40435f1a9fbe76c9)

	client.handleTradeEvent(body)

	select {
	case event := <-callbackEvents:
		if event.Symbol != "XAGEUR" {
			t.Fatalf("symbol = %q, want XAGEUR", event.Symbol)
		}
		if event.TradeAction != wire.TradePending {
			t.Fatalf("trade action = %d, want %d", event.TradeAction, wire.TradePending)
		}
		if event.Type != wire.TypeBuyLimit {
			t.Fatalf("trade type = %d, want %d", event.Type, wire.TypeBuyLimit)
		}
		if event.Order != 34609297 || event.Retcode != 10008 {
			t.Fatalf("trade event identifiers = %+v", event)
		}
		if event.Volume != 100 {
			t.Fatalf("volume = %v, want 100", event.Volume)
		}
	default:
		t.Fatal("trade callback was not invoked")
	}
}

func TestHandleTradeEventIncludesClosingPositionReference(t *testing.T) {
	client := &Client{
		tradeEvents: make(chan TradeEvent, 1),
	}
	body := make([]byte, 4+wire.OpSize+36)
	op := wire.PackOp(wire.OpParams{
		TradeAction:   wire.TradeMarket,
		Symbol:        "XAGEUR",
		TradeType:     wire.TypeSell,
		TradePosition: 34609297,
	})
	copy(body[4:], op)
	resultOffset := 4 + wire.OpSize
	binary.LittleEndian.PutUint32(body[resultOffset:resultOffset+4], RetcodeDone)
	binary.LittleEndian.PutUint64(body[resultOffset+12:resultOffset+20], 34609297)

	client.handleTradeEvent(body)
	event := <-client.tradeEvents
	if event.TradePosition != 34609297 {
		t.Fatalf("trade position = %d, want 34609297", event.TradePosition)
	}
}
