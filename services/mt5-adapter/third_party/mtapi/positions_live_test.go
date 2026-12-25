package mtapi

import (
	"math"
	"testing"
)

func TestPositionProfitsRevaluesMatchingPositionsFromStreamedQuote(t *testing.T) {
	client := &Client{
		account:             Account{Currency: "USD"},
		hasPositionSnapshot: true,
		positionSnapshot: map[int64]Position{
			1001: {Ticket: 1001, Symbol: "EURUSD", Type: TypeBuy, Volume: 0.1, Price: 1.1, Profit: 7},
			1002: {Ticket: 1002, Symbol: "EURUSD", Type: TypeSell, Volume: 0.1, Price: 1.2, Profit: 8},
			1003: {Ticket: 1003, Symbol: "USDJPY", Type: TypeBuy, Volume: 0.1, Price: 150, Profit: 9},
		},
		symbols: map[string]*Symbol{
			"EURUSD": {Name: "EURUSD", ContractSize: 100000},
			"USDJPY": {Name: "USDJPY", ContractSize: 100000},
		},
	}

	updates := client.PositionProfits(Quote{
		Symbol: "EURUSD",
		Bid:    1.11,
		Ask:    1.12,
	})

	if len(updates) != 2 {
		t.Fatalf("updates = %+v, want two EURUSD positions", updates)
	}
	profits := make(map[int64]float64, len(updates))
	for _, update := range updates {
		profits[update.Ticket] = update.Profit
	}
	if math.Abs(profits[1001]-100) > 1e-8 {
		t.Fatalf("buy profit = %v, want 100", profits[1001])
	}
	if math.Abs(profits[1002]-800) > 1e-8 {
		t.Fatalf("sell profit = %v, want 800", profits[1002])
	}
	if got := client.positionSnapshot[1001].Profit; math.Abs(got-100) > 1e-8 {
		t.Fatalf("cached buy profit = %v, want 100", got)
	}
	if got := client.positionSnapshot[1003].Profit; got != 9 {
		t.Fatalf("unrelated position profit = %v, want unchanged 9", got)
	}
}

func TestPositionProfitsKeepsServerValueWhenCurrencyCannotBeConverted(t *testing.T) {
	client := &Client{
		account:             Account{Currency: "USD"},
		hasPositionSnapshot: true,
		positionSnapshot: map[int64]Position{
			1001: {Ticket: 1001, Symbol: "USDJPY", Type: TypeBuy, Volume: 0.1, Price: 150, Profit: 12},
		},
		symbols: map[string]*Symbol{
			"USDJPY": {Name: "USDJPY", ContractSize: 100000},
		},
	}

	updates := client.PositionProfits(Quote{Symbol: "USDJPY", Bid: 151, Ask: 151.01})
	if len(updates) != 0 {
		t.Fatalf("updates = %+v, want no updates for non-account profit currency", updates)
	}
	if got := client.positionSnapshot[1001].Profit; got != 12 {
		t.Fatalf("profit = %v, want original broker value 12", got)
	}
}
