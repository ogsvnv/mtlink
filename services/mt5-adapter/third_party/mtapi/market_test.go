package mtapi

import (
	"bytes"
	"compress/zlib"
	"encoding/binary"
	"math"
	"testing"

	"github.com/voorz/mtapi/internal/wire"
)

func TestParseSymbolsPreservesBrokerGroupPath(t *testing.T) {
	record := make([]byte, wire.SymbolSchema.Size())
	copy(record[0:64], wire.EncodeUTF16LE("EURUSDrfd"))
	binary.LittleEndian.PutUint32(record[192:196], 5)
	binary.LittleEndian.PutUint32(record[196:200], 42)
	copy(record[200:456], wire.EncodeUTF16LE("Forex\\Majors\\EURUSDrfd"))

	raw := make([]byte, 4)
	binary.LittleEndian.PutUint32(raw, 1)
	raw = append(raw, record...)

	var compressed bytes.Buffer
	writer := zlib.NewWriter(&compressed)
	if _, err := writer.Write(raw); err != nil {
		t.Fatal(err)
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	body := append(make([]byte, 4), compressed.Bytes()...)
	symbols, err := parseSymbols(body)
	if err != nil {
		t.Fatal(err)
	}
	symbol, ok := symbols["EURUSDrfd"]
	if !ok {
		t.Fatal("expected symbol in parsed directory")
	}
	if symbol.Path != "Forex\\Majors\\EURUSDrfd" {
		t.Fatalf("path = %q, want broker path", symbol.Path)
	}
}

func TestHandleQuoteRetainsNonZeroPricesForPartialUpdates(t *testing.T) {
	client := &Client{
		symbols: map[string]*Symbol{
			"EURUSD": {Name: "EURUSD", ID: 7, Digits: 2},
		},
		symbolByID: map[int64]string{7: "EURUSD"},
		quotes: map[string]Quote{
			"EURUSD": {Symbol: "EURUSD", SymbolID: 7, Bid: 1.10, Ask: 1.12, RawBid: 110, RawAsk: 112},
		},
	}
	body := make([]byte, wire.QuoteSchema.Size())
	binary.LittleEndian.PutUint32(body[0:4], 7)
	binary.LittleEndian.PutUint64(body[12:20], math.Float64bits(0))
	binary.LittleEndian.PutUint64(body[20:28], math.Float64bits(113))
	client.handleQuote(body)
	quote, ok := client.Quote("EURUSD")
	if !ok || quote.Bid != 1.10 || quote.Ask != 1.13 {
		t.Fatalf("quote = %+v, want bid 1.10 and ask 1.13", quote)
	}
}

func TestHandleQuoteDoesNotCacheZeroPricesWithoutPreviousQuote(t *testing.T) {
	client := &Client{
		symbols:    map[string]*Symbol{"EURUSD": {Name: "EURUSD", ID: 7, Digits: 2}},
		symbolByID: map[int64]string{7: "EURUSD"},
		quotes:     make(map[string]Quote),
	}
	body := make([]byte, wire.QuoteSchema.Size())
	binary.LittleEndian.PutUint32(body[0:4], 7)
	binary.LittleEndian.PutUint64(body[12:20], math.Float64bits(0))
	binary.LittleEndian.PutUint64(body[20:28], math.Float64bits(0))
	client.handleQuote(body)
	if _, ok := client.Quote("EURUSD"); ok {
		t.Fatal("zero-valued quote must not be cached")
	}
}
