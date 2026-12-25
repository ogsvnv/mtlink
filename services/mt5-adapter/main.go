package main

import (
	"context"
	"crypto/subtle"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log"
	"math"
	"net"
	"net/http"
	"os"
	"os/signal"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/voorz/mtapi"
	"github.com/voorz/mtapi/workers"
)

const (
	defaultAddr       = ":8081"
	requestTimeout    = 15 * time.Second
	connectTimeout    = 45 * time.Second
	maxRequestBody    = 8 << 10
	maxActiveSessions = 32
	minTokenLength    = 32
)

type apiServer struct {
	pool                  *workers.Pool
	quoteHub              *quoteStreamHub
	profilePoolsMu        sync.RWMutex
	profilePools          map[string]*workers.Pool
	directory             *mtapi.DirectoryCache
	defaultWSHost         string
	tlsServerName         string
	tlsInsecureSkipVerify bool
	serverTimeOffset      time.Duration
	sessionOffsetsMu      sync.RWMutex
	sessionOffsets        map[workers.Key]time.Duration
	mu                    sync.Mutex
	connecting            map[workers.Key]struct{}
	symbolCacheMu         sync.Mutex
	symbolCaches          map[workers.Key]*symbolCache
	journal               *journalDispatcher
}

type symbolSource interface {
	Symbols(context.Context) (map[string]mtapi.Symbol, error)
	Symbol(string) (mtapi.Symbol, bool)
}

type symbolCache struct {
	mu     sync.Mutex
	names  []string
	loaded bool
}

type apiError struct {
	Code    string `json:"code"`
	Message string `json:"message"`
}

type errorResponse struct {
	Error apiError `json:"error"`
}

type connectRequest struct {
	Login                   uint64  `json:"login"`
	AccountID               string  `json:"account_id"`
	Password                string  `json:"password"`
	Server                  string  `json:"server"`
	ProfileKey              string  `json:"profile_key"`
	WSHost                  *string `json:"ws_host"`
	TLSServerName           *string `json:"tls_server_name"`
	ServerTimeOffsetSeconds *int64  `json:"server_time_offset_seconds"`
}

type sessionResponse struct {
	Login          uint64     `json:"login"`
	Server         string     `json:"server"`
	ProfileKey     string     `json:"profile_key,omitempty"`
	State          string     `json:"state"`
	Since          time.Time  `json:"since"`
	ConnectedSince *time.Time `json:"connected_since,omitempty"`
	Reconnects     int        `json:"reconnects"`
	HasError       bool       `json:"has_error"`
	ErrorCode      string     `json:"error_code,omitempty"`
	ErrorMessage   string     `json:"error_message,omitempty"`
}

type accountResponse struct {
	Login               int64   `json:"login"`
	Balance             float64 `json:"balance"`
	Credit              float64 `json:"credit"`
	Equity              float64 `json:"equity"`
	Margin              float64 `json:"margin"`
	FreeMargin          float64 `json:"free_margin"`
	Currency            string  `json:"currency"`
	Group               string  `json:"group"`
	Leverage            int     `json:"leverage"`
	Server              string  `json:"server"`
	Profit              float64 `json:"profit"`
	FreeMarginAvailable bool    `json:"free_margin_available"`
}

type symbolResponse struct {
	Name                   string  `json:"name"`
	Path                   string  `json:"path"`
	ID                     int64   `json:"id"`
	SpecificationAvailable bool    `json:"specification_available"`
	Digits                 int     `json:"digits"`
	Point                  float64 `json:"point"`
	Spread                 int     `json:"spread"`
	TradeMode              int     `json:"trade_mode"`
	ContractSize           float64 `json:"contract_size"`
	TickValue              float64 `json:"tick_value"`
	TickSize               float64 `json:"tick_size"`
	CalcMode               int     `json:"calc_mode"`
	MinVolumeRaw           int64   `json:"min_volume_raw"`
	MaxVolumeRaw           int64   `json:"max_volume_raw"`
	VolumeStepRaw          int64   `json:"volume_step_raw"`
}

type quoteResponse struct {
	Symbol string    `json:"symbol"`
	Bid    float64   `json:"bid"`
	Ask    float64   `json:"ask"`
	Time   time.Time `json:"time"`
}

type positionResponse struct {
	Ticket     int64     `json:"ticket"`
	Symbol     string    `json:"symbol"`
	Side       string    `json:"side"`
	Volume     float64   `json:"volume"`
	OpenPrice  float64   `json:"open_price"`
	StopLoss   float64   `json:"stop_loss"`
	TakeProfit float64   `json:"take_profit"`
	Profit     float64   `json:"profit"`
	Swap       float64   `json:"swap"`
	Commission float64   `json:"commission"`
	Comment    string    `json:"comment"`
	OpenedAt   time.Time `json:"opened_at"`
	Magic      int64     `json:"magic"`
}

type orderResponse struct {
	Ticket int64   `json:"ticket"`
	Symbol string  `json:"symbol"`
	Type   string  `json:"type"`
	Volume float64 `json:"volume"`
	Price  float64 `json:"price"`
}

type dealResponse struct {
	Ticket     int64     `json:"ticket"`
	Order      int64     `json:"order"`
	Position   int64     `json:"position"`
	Symbol     string    `json:"symbol"`
	Side       string    `json:"side"`
	Entry      string    `json:"entry"`
	Volume     float64   `json:"volume"`
	Price      float64   `json:"price"`
	Profit     float64   `json:"profit"`
	Commission float64   `json:"commission"`
	Swap       float64   `json:"swap"`
	Comment    string    `json:"comment"`
	ExecutedAt time.Time `json:"executed_at"`
	Magic      int64     `json:"magic"`
}

type serverSearchResponse struct {
	Results []serverCompanyResponse `json:"results"`
}

type serverCompanyResponse struct {
	Company string               `json:"company"`
	Servers []serverInfoResponse `json:"servers"`
}

type serverInfoResponse struct {
	Name   string `json:"name"`
	Site   string `json:"site"`
	IsDemo bool   `json:"is_demo"`
}

type tradeRequest struct {
	Operation  string   `json:"operation"`
	Symbol     string   `json:"symbol"`
	Side       string   `json:"side"`
	OrderType  string   `json:"order_type"`
	Volume     float64  `json:"volume"`
	Price      float64  `json:"price"`
	Ticket     int64    `json:"ticket"`
	StopLoss   *float64 `json:"stop_loss"`
	TakeProfit *float64 `json:"take_profit"`
	RequestID  string   `json:"request_id"`
	Comment    string   `json:"comment"`
}

func normalizeTradeComment(value string) string {
	comment := []rune(strings.TrimSpace(value))
	if len(comment) > 31 {
		comment = comment[:31]
	}
	return string(comment)
}

type tradeResponse struct {
	Operation string  `json:"operation"`
	Status    string  `json:"status"`
	Retcode   int     `json:"retcode"`
	Deal      int64   `json:"deal"`
	Order     int64   `json:"order"`
	Position  int64   `json:"position"`
	Volume    float64 `json:"volume"`
	Price     float64 `json:"price"`
	Comment   string  `json:"comment"`
}

type candleResponse struct {
	Time       time.Time `json:"time"`
	Open       float64   `json:"open"`
	High       float64   `json:"high"`
	Low        float64   `json:"low"`
	Close      float64   `json:"close"`
	TickVolume int64     `json:"tick_volume"`
	Spread     int       `json:"spread"`
}

func main() {
	token := strings.TrimSpace(os.Getenv("MT5_ADAPTER_API_TOKEN"))
	if len(token) < minTokenLength {
		log.Fatalf("MT5_ADAPTER_API_TOKEN must contain at least %d bytes", minTokenLength)
	}

	addr := strings.TrimSpace(os.Getenv("MT5_ADAPTER_ADDR"))
	if addr == "" {
		addr = defaultAddr
	}

	pool := workers.NewPool()

	tlsInsecureSkipVerify, err := strconv.ParseBool(strings.TrimSpace(os.Getenv("MT5_TLS_INSECURE_SKIP_VERIFY")))
	if err != nil && strings.TrimSpace(os.Getenv("MT5_TLS_INSECURE_SKIP_VERIFY")) != "" {
		log.Fatalf("MT5_TLS_INSECURE_SKIP_VERIFY must be a boolean: %v", err)
	}
	serverTimeOffset, err := configuredMT5ServerTimeOffset()
	if err != nil {
		log.Fatalf("invalid MT5_SERVER_TIME_OFFSET: %v", err)
	}
	api := newAPIServer(
		pool,
		mtapi.NewDirectoryCache(24*time.Hour),
		configuredMT5Host(),
		strings.TrimSpace(os.Getenv("MT5_TLS_SERVER_NAME")),
		tlsInsecureSkipVerify,
		serverTimeOffset,
	)
	api.journal = newJournalDispatcher(strings.TrimSpace(os.Getenv("MTLINK_JOURNAL_URL")), token)
	defer api.journal.Close()
	defer api.stopAll()
	server := &http.Server{
		Addr:              addr,
		Handler:           api.handler(token),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      60 * time.Second,
		IdleTimeout:       60 * time.Second,
	}

	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()

	go func() {
		<-ctx.Done()
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		_ = server.Shutdown(shutdownCtx)
	}()

	log.Printf("MT5 adapter listening on %s", addr)
	if err := server.ListenAndServe(); err != nil && !errors.Is(err, http.ErrServerClosed) {
		log.Fatalf("HTTP server failed: %v", err)
	}
}

func newHandler(
	token string,
	pool *workers.Pool,
	directory *mtapi.DirectoryCache,
	defaultWSHost string,
	tlsServerName string,
	tlsInsecureSkipVerify bool,
	serverTimeOffset time.Duration,
) http.Handler {
	return newAPIServer(
		pool,
		directory,
		defaultWSHost,
		tlsServerName,
		tlsInsecureSkipVerify,
		serverTimeOffset,
	).handler(token)
}

func newAPIServer(
	pool *workers.Pool,
	directory *mtapi.DirectoryCache,
	defaultWSHost string,
	tlsServerName string,
	tlsInsecureSkipVerify bool,
	serverTimeOffset time.Duration,
) *apiServer {
	return &apiServer{
		pool:                  pool,
		profilePools:          make(map[string]*workers.Pool),
		directory:             directory,
		defaultWSHost:         defaultWSHost,
		tlsServerName:         tlsServerName,
		tlsInsecureSkipVerify: tlsInsecureSkipVerify,
		serverTimeOffset:      serverTimeOffset,
		sessionOffsets:        make(map[workers.Key]time.Duration),
		connecting:            make(map[workers.Key]struct{}),
		symbolCaches:          make(map[workers.Key]*symbolCache),
		quoteHub:              newQuoteStreamHub(),
	}
}

func (s *apiServer) handler(token string) http.Handler {
	protected := http.NewServeMux()
	protected.HandleFunc("GET /v1/status", s.status)
	protected.HandleFunc("POST /v1/sessions", s.connect)
	protected.HandleFunc("GET /v1/servers/search", s.searchServers)
	protected.HandleFunc("GET /v1/sessions/{login}/status", s.sessionStatus)
	protected.HandleFunc("DELETE /v1/sessions/{login}", s.disconnect)
	protected.HandleFunc("GET /v1/sessions/{login}/account", s.account)
	protected.HandleFunc("GET /v1/sessions/{login}/symbols", s.symbols)
	protected.HandleFunc("GET /v1/sessions/{login}/quotes", s.quotes)
	protected.HandleFunc("GET /v1/sessions/{login}/quotes/stream", s.quoteStream)
	protected.HandleFunc("GET /v1/sessions/{login}/quotes/{symbol}", s.quote)
	protected.HandleFunc("GET /v1/sessions/{login}/positions", s.positions)
	protected.HandleFunc("GET /v1/sessions/{login}/orders", s.orders)
	protected.HandleFunc("GET /v1/sessions/{login}/deals", s.deals)
	protected.HandleFunc("GET /v1/sessions/{login}/candles/{symbol}", s.candles)
	protected.HandleFunc("POST /v1/sessions/{login}/trade", s.trade)

	root := http.NewServeMux()
	root.HandleFunc("GET /healthz", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, http.StatusOK, map[string]string{"status": "ok"})
	})
	root.Handle("/v1", authenticate(token, protected))
	root.Handle("/v1/", authenticate(token, protected))
	return root
}

func (s *apiServer) profilePool(profileKey string, create bool) *workers.Pool {
	profileKey = strings.TrimSpace(profileKey)
	if profileKey == "" {
		return s.pool
	}

	s.profilePoolsMu.RLock()
	pool := s.profilePools[profileKey]
	s.profilePoolsMu.RUnlock()
	if pool != nil || !create {
		return pool
	}

	s.profilePoolsMu.Lock()
	defer s.profilePoolsMu.Unlock()
	if pool = s.profilePools[profileKey]; pool == nil {
		pool = workers.NewPool()
		s.profilePools[profileKey] = pool
	}
	return pool
}

func (s *apiServer) allPools() map[string]*workers.Pool {
	s.profilePoolsMu.RLock()
	defer s.profilePoolsMu.RUnlock()

	pools := make(map[string]*workers.Pool, len(s.profilePools)+1)
	pools[""] = s.pool
	for profileKey, pool := range s.profilePools {
		pools[profileKey] = pool
	}
	return pools
}

func (s *apiServer) activeSessionCount() int {
	total := 0
	for _, pool := range s.allPools() {
		total += pool.Len()
	}
	return total
}

func (s *apiServer) stopAll() {
	for _, pool := range s.allPools() {
		pool.StopAll()
	}
}

func authenticate(token string, next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		const prefix = "Bearer "
		header := r.Header.Get("Authorization")
		if token == "" || !strings.HasPrefix(header, prefix) {
			writeError(w, http.StatusUnauthorized, "unauthorized", "valid bearer token required")
			return
		}
		provided := strings.TrimSpace(strings.TrimPrefix(header, prefix))
		if subtle.ConstantTimeCompare([]byte(provided), []byte(token)) != 1 {
			writeError(w, http.StatusUnauthorized, "unauthorized", "valid bearer token required")
			return
		}
		next.ServeHTTP(w, r)
	})
}

func (s *apiServer) status(w http.ResponseWriter, _ *http.Request) {
	result := make([]sessionResponse, 0, s.activeSessionCount())
	for profileKey, pool := range s.allPools() {
		for _, status := range pool.Statuses() {
			session := toSessionResponse(status)
			session.ProfileKey = profileKey
			result = append(result, session)
		}
	}
	sort.Slice(result, func(i, j int) bool {
		if result[i].ProfileKey != result[j].ProfileKey {
			return result[i].ProfileKey < result[j].ProfileKey
		}
		if result[i].Server != result[j].Server {
			return result[i].Server < result[j].Server
		}
		return result[i].Login < result[j].Login
	})
	writeJSON(w, http.StatusOK, map[string]any{
		"active_sessions": len(result),
		"sessions":        result,
	})
}

func (s *apiServer) connect(w http.ResponseWriter, r *http.Request) {
	var input connectRequest
	if err := decodeJSON(w, r, &input); err != nil {
		if isBodyTooLarge(err) {
			writeError(w, http.StatusRequestEntityTooLarge, "body_too_large", "request body exceeds the allowed size")
			return
		}
		writeError(w, http.StatusBadRequest, "invalid_request", "invalid JSON request")
		return
	}
	input.Server = strings.TrimSpace(input.Server)
	input.AccountID = strings.TrimSpace(input.AccountID)
	if input.AccountID != "" && !isUUID(input.AccountID) {
		writeError(w, http.StatusBadRequest, "invalid_account_id", "account_id must be a UUID")
		return
	}
	if input.Login == 0 || input.Password == "" || input.Server == "" {
		writeError(w, http.StatusBadRequest, "missing_credentials", "login, password and server are required")
		return
	}

	wsHost := s.defaultWSHost
	if input.WSHost != nil {
		wsHost = strings.TrimSpace(*input.WSHost)
	}
	profileKey := strings.TrimSpace(input.ProfileKey)
	pool := s.profilePool(profileKey, true)
	workerServer := input.Server
	if profileKey != "" {
		workerServer = profileKey + "::" + input.Server
	}
	key := workers.Key{Login: input.Login, Server: workerServer}
	workerKey := workers.Key{Login: input.Login, Server: input.Server}
	tlsServerName := s.tlsServerName
	if input.TLSServerName != nil {
		tlsServerName = strings.TrimSpace(*input.TLSServerName)
	}
	serverTimeOffset := s.serverTimeOffset
	if input.ServerTimeOffsetSeconds != nil {
		seconds := *input.ServerTimeOffsetSeconds
		if seconds < -14*60*60 || seconds > 14*60*60 {
			writeError(w, http.StatusBadRequest, "invalid_server_time_offset", "server time offset must be between -14 and 14 hours")
			return
		}
		serverTimeOffset = time.Duration(seconds) * time.Second
	}
	s.mu.Lock()
	if _, pending := s.connecting[key]; pending {
		s.mu.Unlock()
		writeError(w, http.StatusConflict, "session_connecting", "a connection attempt for this account is already in progress")
		return
	}
	if _, exists := pool.Get(workerKey); exists {
		s.mu.Unlock()
		writeError(w, http.StatusConflict, "session_exists", "disconnect the existing session before reconnecting with new credentials")
		return
	}
	if s.activeSessionCount()+len(s.connecting) >= maxActiveSessions {
		s.mu.Unlock()
		writeError(w, http.StatusTooManyRequests, "session_limit", "maximum number of active sessions reached")
		return
	}
	s.connecting[key] = struct{}{}
	s.mu.Unlock()
	defer func() {
		s.mu.Lock()
		delete(s.connecting, key)
		s.mu.Unlock()
	}()

	cfg := mtapi.Config{
		Login:         input.Login,
		Password:      input.Password,
		Server:        input.Server,
		Host:          wsHost,
		Timeout:       10 * time.Second,
		AutoReconnect: true,
		Directory:     s.directory,
		TLSConfig:     newTLSConfig(tlsServerName, s.tlsInsecureSkipVerify),
	}

	ctx, cancel := context.WithTimeout(r.Context(), connectTimeout)
	defer cancel()
	worker, err := pool.GetOrStart(ctx, cfg)
	if err != nil {
		code, message := connectionDiagnostic(err)
		pool.Stop(workerKey)
		log.Printf("MT5 connection failed: login=%d server=%q code=%s", input.Login, input.Server, code)
		status := http.StatusBadGateway
		if code == "broker_auth_failed" {
			status = http.StatusUnauthorized
		}
		writeError(w, status, code, message)
		return
	}
	s.setSessionTimeOffset(key, serverTimeOffset)
	if input.AccountID != "" {
		s.registerJournalCallbacks(worker, input.AccountID)
	}
	writeJSON(w, http.StatusCreated, toSessionResponse(worker.Status()))
}

func (s *apiServer) registerJournalCallbacks(worker *workers.Worker, accountID string) {
	if s.journal == nil || worker == nil || !isUUID(accountID) {
		return
	}
	key := worker.Key()
	worker.OnTrade(func(event mtapi.TradeEvent) {
		s.journal.EnqueueTrade(accountID, key.Login, key.Server, event)
	})
	worker.OnReconnect(func() {
		s.journal.EnqueueReconnect(
			accountID,
			key.Login,
			key.Server,
			worker.Status().Reconnects,
		)
	})
}

func (s *apiServer) disconnect(w http.ResponseWriter, r *http.Request) {
	key, ok := sessionKey(w, r)
	if !ok {
		return
	}
	profileKey := strings.TrimSpace(r.URL.Query().Get("profile_key"))
	pool := s.profilePool(profileKey, false)
	workerKey := requestWorkerKey(r, key)
	if pool == nil || !pool.Stop(workerKey) {
		writeError(w, http.StatusNotFound, "session_not_found", "session not found")
		return
	}
	s.forgetSymbols(key)
	s.forgetSessionTimeOffset(key)
	w.WriteHeader(http.StatusNoContent)
}

func (s *apiServer) sessionStatus(w http.ResponseWriter, r *http.Request) {
	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	writeJSON(w, http.StatusOK, toSessionResponse(worker.Status()))
}

func (s *apiServer) account(w http.ResponseWriter, r *http.Request) {
	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	ctx, cancel := requestContext(r)
	defer cancel()
	account, err := worker.Account(ctx)
	if err != nil {
		writeBrokerError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, accountResponse{
		Login:               account.Login,
		Balance:             account.Balance,
		Credit:              account.Credit,
		Equity:              account.Equity,
		Margin:              account.Margin,
		FreeMargin:          math.Max(0, account.Equity-account.Margin),
		Currency:            account.Currency,
		Group:               account.Group,
		Leverage:            account.Leverage,
		Server:              account.Server,
		Profit:              account.Profit,
		FreeMarginAvailable: true,
	})
}

func (s *apiServer) symbols(w http.ResponseWriter, r *http.Request) {
	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	client, ok := s.client(w, worker)
	if !ok {
		return
	}
	ctx, cancel := requestContext(r)
	defer cancel()

	key := scopedSessionKey(r, worker)
	symbols, err := s.cachedSymbols(ctx, key, client)
	if err != nil {
		writeBrokerError(w, err)
		return
	}

	result := make([]symbolResponse, 0, len(symbols))
	for _, symbol := range symbols {
		result = append(result, symbolResponse{
			Name:                   symbol.Name,
			Path:                   symbol.Path,
			ID:                     symbol.ID,
			SpecificationAvailable: symbol.Point > 0 && symbol.ContractSize > 0,
			Digits:                 symbol.Digits,
			Point:                  symbol.Point,
			Spread:                 symbol.Spread,
			TradeMode:              symbol.TradeMode,
			ContractSize:           symbol.ContractSize,
			TickValue:              symbol.TickValue,
			TickSize:               symbol.TickSize,
			CalcMode:               symbol.CalcMode,
			MinVolumeRaw:           symbol.MinVolume,
			MaxVolumeRaw:           symbol.MaxVolume,
			VolumeStepRaw:          symbol.VolumeStep,
		})
	}
	writeJSON(w, http.StatusOK, map[string]any{"results": result})
}

func (s *apiServer) cachedSymbols(
	ctx context.Context,
	key workers.Key,
	source symbolSource,
) ([]mtapi.Symbol, error) {
	s.symbolCacheMu.Lock()
	cache, exists := s.symbolCaches[key]
	if !exists {
		cache = &symbolCache{}
		s.symbolCaches[key] = cache
	}
	s.symbolCacheMu.Unlock()

	cache.mu.Lock()
	defer cache.mu.Unlock()

	if !cache.loaded {
		directory, err := source.Symbols(ctx)
		if err != nil {
			return nil, err
		}
		cache.names = make([]string, 0, len(directory))
		for name := range directory {
			cache.names = append(cache.names, name)
		}
		sort.Strings(cache.names)
		cache.loaded = true
	}

	result := make([]mtapi.Symbol, 0, len(cache.names))
	for _, name := range cache.names {
		if symbol, ok := source.Symbol(name); ok {
			result = append(result, symbol)
		}
	}
	return result, nil
}

func (s *apiServer) setSessionTimeOffset(key workers.Key, offset time.Duration) {
	s.sessionOffsetsMu.Lock()
	s.sessionOffsets[key] = offset
	s.sessionOffsetsMu.Unlock()
}

func (s *apiServer) sessionTimeOffset(key workers.Key) time.Duration {
	s.sessionOffsetsMu.RLock()
	defer s.sessionOffsetsMu.RUnlock()
	if offset, exists := s.sessionOffsets[key]; exists {
		return offset
	}
	return s.serverTimeOffset
}

func (s *apiServer) forgetSessionTimeOffset(key workers.Key) {
	s.sessionOffsetsMu.Lock()
	delete(s.sessionOffsets, key)
	s.sessionOffsetsMu.Unlock()
}

func (s *apiServer) forgetSymbols(key workers.Key) {
	s.symbolCacheMu.Lock()
	delete(s.symbolCaches, key)
	s.symbolCacheMu.Unlock()
}

func (s *apiServer) quotes(w http.ResponseWriter, r *http.Request) {
	rawSymbols := strings.TrimSpace(r.URL.Query().Get("symbols"))
	if rawSymbols == "" {
		writeError(w, http.StatusBadRequest, "missing_symbols", "symbols query parameter is required")
		return
	}

	names := strings.Split(rawSymbols, ",")
	if len(names) > 100 {
		writeError(w, http.StatusBadRequest, "too_many_symbols", "at most 100 symbols may be requested")
		return
	}
	seen := make(map[string]struct{}, len(names))
	for i, name := range names {
		name = strings.TrimSpace(name)
		if name == "" || len(name) > 32 {
			writeError(w, http.StatusBadRequest, "invalid_symbols", "each symbol must contain 1 to 32 characters")
			return
		}
		if _, exists := seen[name]; exists {
			writeError(w, http.StatusBadRequest, "duplicate_symbols", "symbols must be unique")
			return
		}
		seen[name] = struct{}{}
		names[i] = name
	}

	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	client, ok := s.client(w, worker)
	if !ok {
		return
	}
	ctx, cancel := requestContext(r)
	defer cancel()
	quotes, err := client.SubscribeQuotes(ctx, names)
	if err != nil {
		writeBrokerError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"results": quoteResponses(names, quotes),
	})
}

func quoteResponses(names []string, quotes map[string]mtapi.Quote) []quoteResponse {
	result := make([]quoteResponse, 0, len(quotes))
	for _, name := range names {
		quote, exists := quotes[name]
		if !exists || quote.Bid <= 0 || quote.Ask <= 0 || quote.Ask < quote.Bid {
			continue
		}
		result = append(result, quoteResponse{
			Symbol: quote.Symbol,
			Bid:    quote.Bid,
			Ask:    quote.Ask,
			Time:   quote.Time,
		})
	}
	return result
}

func (s *apiServer) quote(w http.ResponseWriter, r *http.Request) {
	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	client, ok := s.client(w, worker)
	if !ok {
		return
	}
	symbol := strings.TrimSpace(r.PathValue("symbol"))
	if symbol == "" {
		writeError(w, http.StatusBadRequest, "invalid_symbol", "symbol is required")
		return
	}
	ctx, cancel := requestContext(r)
	defer cancel()
	quote, err := client.SubscribeQuote(ctx, symbol)
	if err != nil {
		writeBrokerError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, quoteResponse{
		Symbol: quote.Symbol,
		Bid:    quote.Bid,
		Ask:    quote.Ask,
		Time:   quote.Time,
	})
}

func (s *apiServer) searchServers(w http.ResponseWriter, r *http.Request) {
	company := strings.TrimSpace(r.URL.Query().Get("company"))
	if len(company) < 2 || len(company) > 120 {
		writeError(w, http.StatusBadRequest, "invalid_company", "company must contain 2 to 120 characters")
		return
	}

	ctx, cancel := requestContext(r)
	defer cancel()
	companies, err := s.directory.SearchServers(ctx, company, nil)
	if err != nil {
		writeBrokerError(w, err)
		return
	}

	result := serverSearchResponse{Results: make([]serverCompanyResponse, 0, len(companies))}
	for _, item := range companies {
		companyResult := serverCompanyResponse{
			Company: item.Company,
			Servers: make([]serverInfoResponse, 0, len(item.Results)),
		}
		for _, server := range item.Results {
			companyResult.Servers = append(companyResult.Servers, serverInfoResponse{
				Name: server.Name, Site: server.Site, IsDemo: server.IsDemo,
			})
		}
		result.Results = append(result.Results, companyResult)
	}
	writeJSON(w, http.StatusOK, result)
}

const mt5RetcodePlaced = 10008

func normalizeTradeStatus(operation string, retcode int) (string, bool) {
	if operation == "place_pending_order" && retcode == mt5RetcodePlaced {
		return "placed", true
	}
	switch retcode {
	case mtapi.RetcodeDone:
		return "filled", true
	case mtapi.RetcodeDonePartial:
		return "partially_filled", true
	default:
		return "", false
	}
}

func (s *apiServer) trade(w http.ResponseWriter, r *http.Request) {
	var input tradeRequest
	if err := decodeJSON(w, r, &input); err != nil {
		if isBodyTooLarge(err) {
			writeError(w, http.StatusRequestEntityTooLarge, "body_too_large", "request body exceeds the allowed size")
			return
		}
		writeError(w, http.StatusBadRequest, "invalid_request", "invalid JSON trade request")
		return
	}
	input.Operation = strings.TrimSpace(input.Operation)
	input.Symbol = strings.TrimSpace(input.Symbol)
	input.Side = strings.TrimSpace(strings.ToLower(input.Side))
	input.OrderType = strings.TrimSpace(strings.ToLower(input.OrderType))
	if input.Volume < 0 || input.Price < 0 ||
		math.IsNaN(input.Volume) || math.IsInf(input.Volume, 0) ||
		math.IsNaN(input.Price) || math.IsInf(input.Price, 0) {
		writeError(w, http.StatusBadRequest, "invalid_trade_values", "volume and price must be finite non-negative numbers")
		return
	}
	if input.StopLoss != nil && (math.IsNaN(*input.StopLoss) || math.IsInf(*input.StopLoss, 0) || *input.StopLoss < 0) {
		writeError(w, http.StatusBadRequest, "invalid_stop_loss", "stop_loss must be a finite non-negative number")
		return
	}
	if input.TakeProfit != nil && (math.IsNaN(*input.TakeProfit) || math.IsInf(*input.TakeProfit, 0) || *input.TakeProfit < 0) {
		writeError(w, http.StatusBadRequest, "invalid_take_profit", "take_profit must be a finite non-negative number")
		return
	}

	// Reject malformed trade intents before looking up a live account session.
	switch input.Operation {
	case "market_buy", "market_sell":
		if input.Symbol == "" || input.Volume <= 0 || input.Ticket != 0 {
			writeError(w, http.StatusBadRequest, "invalid_market_order", "symbol and positive volume are required")
			return
		}
	case "place_pending_order":
		if input.Symbol == "" || input.Volume <= 0 || input.Price <= 0 ||
			(input.Side != "buy" && input.Side != "sell") ||
			(input.OrderType != "limit" && input.OrderType != "stop") {
			writeError(w, http.StatusBadRequest, "invalid_pending_order", "symbol, side, supported order type, positive volume and price are required")
			return
		}
	case "close_position":
		if input.Ticket <= 0 || input.Volume <= 0 {
			writeError(w, http.StatusBadRequest, "invalid_position", "ticket and positive close volume are required")
			return
		}
	case "modify_position_protection":
		if input.Ticket <= 0 || (input.StopLoss == nil && input.TakeProfit == nil) {
			writeError(w, http.StatusBadRequest, "invalid_position_protection", "ticket and at least one protective level are required")
			return
		}
	case "cancel_pending_order":
		if input.Ticket <= 0 {
			writeError(w, http.StatusBadRequest, "invalid_order", "ticket is required")
			return
		}
	case "modify_pending_order":
		writeError(w, http.StatusNotImplemented, "operation_not_supported", "pending-order modification is not yet supported")
		return
	default:
		writeError(w, http.StatusBadRequest, "unsupported_operation", "unsupported trade operation")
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
	ctx, cancel := requestContext(r)
	defer cancel()

	stopLoss := 0.0
	if input.StopLoss != nil {
		stopLoss = *input.StopLoss
	}
	takeProfit := 0.0
	if input.TakeProfit != nil {
		takeProfit = *input.TakeProfit
	}
	comment := normalizeTradeComment(input.Comment)
	options := mtapi.TradeOptions{
		SL: stopLoss, TP: takeProfit, Comment: comment,
	}
	var result mtapi.TradeResult
	var err error

	switch input.Operation {
	case "market_buy", "market_sell":
		if input.Symbol == "" || input.Volume <= 0 || input.Ticket != 0 {
			writeError(w, http.StatusBadRequest, "invalid_market_order", "symbol and positive volume are required")
			return
		}
		if _, err = client.SubscribeQuote(ctx, input.Symbol); err == nil {
			if input.Operation == "market_buy" {
				result, err = client.Buy(ctx, input.Symbol, input.Volume, options)
			} else {
				result, err = client.Sell(ctx, input.Symbol, input.Volume, options)
			}
		}

	case "place_pending_order":
		if input.Symbol == "" || input.Volume <= 0 || input.Price <= 0 ||
			(input.Side != "buy" && input.Side != "sell") {
			writeError(w, http.StatusBadRequest, "invalid_pending_order", "symbol, side, positive volume and price are required")
			return
		}
		if _, err = client.SubscribeQuote(ctx, input.Symbol); err == nil {
			switch {
			case input.Side == "buy" && input.OrderType == "limit":
				result, err = client.BuyLimit(ctx, input.Symbol, input.Volume, input.Price, options)
			case input.Side == "sell" && input.OrderType == "limit":
				result, err = client.SellLimit(ctx, input.Symbol, input.Volume, input.Price, options)
			case input.Side == "buy" && input.OrderType == "stop":
				result, err = client.BuyStop(ctx, input.Symbol, input.Volume, input.Price, options)
			case input.Side == "sell" && input.OrderType == "stop":
				result, err = client.SellStop(ctx, input.Symbol, input.Volume, input.Price, options)
			default:
				writeError(w, http.StatusBadRequest, "unsupported_order_type", "only limit and stop pending orders are supported")
				return
			}
		}

	case "close_position":
		if input.Ticket <= 0 || input.Volume <= 0 {
			writeError(w, http.StatusBadRequest, "invalid_position", "ticket and positive close volume are required")
			return
		}
		positions, positionsErr := client.Positions(ctx)
		if positionsErr != nil {
			err = positionsErr
			break
		}
		var found *mtapi.Position
		for index := range positions {
			if positions[index].Ticket == input.Ticket {
				found = &positions[index]
				break
			}
		}
		if found == nil {
			writeError(w, http.StatusNotFound, "position_not_found", "position not found")
			return
		}
		if input.Volume > found.Volume {
			writeError(w, http.StatusBadRequest, "invalid_close_volume", "close volume exceeds the open position volume")
			return
		}
		ref := &mtapi.PositionRef{
			Symbol: found.Symbol, Type: found.Type, Volume: found.Volume,
		}
		if input.Volume >= found.Volume {
			result, err = client.ClosePosition(ctx, input.Ticket, ref, options)
		} else {
			result, err = client.PartialClose(ctx, input.Ticket, input.Volume, ref, options)
		}

	case "modify_position_protection":
		if input.Ticket <= 0 || (input.StopLoss == nil && input.TakeProfit == nil) {
			writeError(w, http.StatusBadRequest, "invalid_position_protection", "ticket and at least one protective level are required")
			return
		}
		positions, positionsErr := client.Positions(ctx)
		if positionsErr != nil {
			err = positionsErr
			break
		}
		var found *mtapi.Position
		for index := range positions {
			if positions[index].Ticket == input.Ticket {
				found = &positions[index]
				break
			}
		}
		if found == nil {
			writeError(w, http.StatusNotFound, "position_not_found", "position not found")
			return
		}
		result, err = client.ModifyPosition(
			ctx, input.Ticket, input.StopLoss, input.TakeProfit,
			&mtapi.PositionRef{Symbol: found.Symbol, Type: found.Type, Volume: found.Volume},
		)

	case "cancel_pending_order":
		if input.Ticket <= 0 {
			writeError(w, http.StatusBadRequest, "invalid_order", "ticket is required")
			return
		}
		orders, ordersErr := client.Orders(ctx)
		if ordersErr != nil {
			err = ordersErr
			break
		}
		var found *mtapi.Order
		for index := range orders {
			if orders[index].Ticket == input.Ticket {
				found = &orders[index]
				break
			}
		}
		if found == nil {
			writeError(w, http.StatusNotFound, "order_not_found", "pending order not found")
			return
		}
		result, err = client.CancelOrder(ctx, input.Ticket, &mtapi.OrderRef{
			Symbol: found.Symbol, Type: found.Type, Volume: found.Volume, Price: found.Price,
		})

	case "modify_pending_order":
		writeError(w, http.StatusNotImplemented, "operation_not_supported", "the MT5 adapter does not yet safely decode pending-order stop levels for modification")
		return
	default:
		writeError(w, http.StatusBadRequest, "unsupported_operation", "unsupported trade operation")
		return
	}

	if err != nil {
		writeTradeError(w, err)
		return
	}
	status, accepted := normalizeTradeStatus(input.Operation, result.Retcode)
	if !accepted {
		writeError(w, http.StatusBadGateway, "invalid_trade_response", "MT5 returned an unsupported trade result")
		return
	}
	writeJSON(w, http.StatusOK, tradeResponse{
		Operation: input.Operation,
		Status:    status,
		Retcode:   result.Retcode,
		Deal:      result.Deal,
		Order:     result.Order,
		Position:  result.Position,
		Volume:    result.Volume,
		Price:     result.Price,
		Comment:   result.Comment,
	})
}

func writeTradeError(w http.ResponseWriter, err error) {
	var tradeErr *mtapi.TradeError
	if errors.As(err, &tradeErr) {
		writeError(
			w, http.StatusUnprocessableEntity, "trade_rejected",
			fmt.Sprintf("MT5 rejected the trade request (retcode %d).", tradeErr.Retcode),
		)
		return
	}
	if errors.Is(err, context.DeadlineExceeded) ||
		errors.Is(err, mtapi.ErrTimeout) ||
		errors.Is(err, mtapi.ErrConnection) ||
		errors.Is(err, mtapi.ErrClosed) {
		writeError(
			w, http.StatusGatewayTimeout, "trade_outcome_unknown",
			"MT5 did not confirm the trade result. Reconcile positions and deal history before retrying.",
		)
		return
	}
	writeBrokerError(w, err)
}

func (s *apiServer) positions(w http.ResponseWriter, r *http.Request) {
	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	ctx, cancel := requestContext(r)
	defer cancel()
	positions, err := worker.Positions(ctx)
	if err != nil {
		log.Printf("MT5 positions request failed")
		writeBrokerError(w, err)
		return
	}
	log.Printf("MT5 positions received: count=%d", len(positions))
	result := make([]positionResponse, 0, len(positions))
	for _, position := range positions {
		result = append(result, positionResponse{
			Ticket:     position.Ticket,
			Symbol:     position.Symbol,
			Side:       sideName(position.Type),
			Volume:     position.Volume,
			OpenPrice:  position.Price,
			StopLoss:   position.SL,
			TakeProfit: position.TP,
			Profit:     position.Profit,
			Swap:       position.Swap,
			Commission: position.Commission,
			Comment:    position.Comment,
			OpenedAt:   brokerServerTimeToUTC(position.Time, s.sessionTimeOffset(scopedSessionKey(r, worker))),
			Magic:      position.Magic,
		})
	}
	writeJSON(w, http.StatusOK, map[string]any{"results": result})
}

func (s *apiServer) orders(w http.ResponseWriter, r *http.Request) {
	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	ctx, cancel := requestContext(r)
	defer cancel()
	orders, err := worker.Orders(ctx)
	if err != nil {
		writeBrokerError(w, err)
		return
	}
	result := make([]orderResponse, 0, len(orders))
	for _, order := range orders {
		result = append(result, orderResponse{
			Ticket: order.Ticket,
			Symbol: order.Symbol,
			Type:   orderTypeName(order.Type),
			Volume: order.Volume,
			Price:  order.Price,
		})
	}
	writeJSON(w, http.StatusOK, map[string]any{"results": result})
}

func (s *apiServer) deals(w http.ResponseWriter, r *http.Request) {
	from, err := parseTime(r.URL.Query().Get("from"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_from", "from must be an RFC3339 timestamp")
		return
	}
	to, err := parseTime(r.URL.Query().Get("to"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_to", "to must be an RFC3339 timestamp")
		return
	}
	if to.IsZero() {
		to = time.Now().UTC()
	}
	if !from.IsZero() && from.After(to) {
		writeError(w, http.StatusBadRequest, "invalid_range", "from must not be later than to")
		return
	}

	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	ctx, cancel := requestContext(r)
	defer cancel()
	offset := s.sessionTimeOffset(scopedSessionKey(r, worker))
	serverFrom := utcToBrokerServerTime(from, offset)
	serverTo := utcToBrokerServerTime(to, offset)
	deals, err := worker.Deals(ctx, serverFrom, serverTo)
	if err != nil {
		writeBrokerError(w, err)
		return
	}
	result := make([]dealResponse, 0, len(deals))
	for _, deal := range deals {
		result = append(result, dealResponse{
			Ticket:     deal.Ticket,
			Order:      deal.Order,
			Position:   deal.Position,
			Symbol:     deal.Symbol,
			Side:       sideName(deal.Type),
			Entry:      dealEntryName(deal.Entry),
			Volume:     deal.Volume,
			Price:      deal.Price,
			Profit:     deal.Profit,
			Commission: deal.Commission,
			Swap:       deal.Swap,
			Comment:    deal.Comment,
			ExecutedAt: brokerServerTimeToUTC(deal.Time, offset),
			Magic:      deal.Magic,
		})
	}
	writeJSON(w, http.StatusOK, map[string]any{"results": result})
}

func (s *apiServer) candles(w http.ResponseWriter, r *http.Request) {
	worker, ok := s.worker(w, r)
	if !ok {
		return
	}
	client, ok := s.client(w, worker)
	if !ok {
		return
	}

	symbol := strings.TrimSpace(r.PathValue("symbol"))
	timeframe, ok := timeframeValue(r.URL.Query().Get("timeframe"))
	if symbol == "" || !ok {
		writeError(w, http.StatusBadRequest, "invalid_candle_request", "symbol and a supported timeframe are required")
		return
	}
	count := 100
	if raw := r.URL.Query().Get("count"); raw != "" {
		parsed, err := strconv.Atoi(raw)
		if err != nil || parsed < 1 || parsed > 1000 {
			writeError(w, http.StatusBadRequest, "invalid_count", "count must be between 1 and 1000")
			return
		}
		count = parsed
	}

	ctx, cancel := requestContext(r)
	defer cancel()
	candles, err := client.Candles(ctx, symbol, timeframe, count)
	if err != nil {
		writeBrokerError(w, err)
		return
	}
	result := make([]candleResponse, 0, len(candles))
	for _, candle := range candles {
		result = append(result, candleResponse{
			Time:       brokerServerTimeToUTC(candle.Time, s.sessionTimeOffset(scopedSessionKey(r, worker))),
			Open:       candle.Open,
			High:       candle.High,
			Low:        candle.Low,
			Close:      candle.Close,
			TickVolume: candle.TickVolume,
			Spread:     candle.Spread,
		})
	}
	writeJSON(w, http.StatusOK, map[string]any{"results": result})
}

func (s *apiServer) worker(w http.ResponseWriter, r *http.Request) (*workers.Worker, bool) {
	key, ok := sessionKey(w, r)
	if !ok {
		return nil, false
	}
	profileKey := strings.TrimSpace(r.URL.Query().Get("profile_key"))
	pool := s.profilePool(profileKey, false)
	var worker *workers.Worker
	exists := false
	if pool != nil {
		worker, exists = pool.Get(requestWorkerKey(r, key))
	}
	if !exists {
		writeError(w, http.StatusNotFound, "session_not_found", "session not found")
		return nil, false
	}
	return worker, true
}

func (s *apiServer) client(w http.ResponseWriter, worker *workers.Worker) (*mtapi.Client, bool) {
	client := worker.Client()
	if client == nil {
		writeError(w, http.StatusServiceUnavailable, "session_unavailable", "broker session is not currently connected")
		return nil, false
	}
	return client, true
}

func sessionKey(w http.ResponseWriter, r *http.Request) (workers.Key, bool) {
	login, err := strconv.ParseUint(r.PathValue("login"), 10, 64)
	if err != nil || login == 0 {
		writeError(w, http.StatusBadRequest, "invalid_login", "login must be a positive account number")
		return workers.Key{}, false
	}
	server := strings.TrimSpace(r.URL.Query().Get("server"))
	if server == "" {
		writeError(w, http.StatusBadRequest, "missing_server", "server query parameter is required")
		return workers.Key{}, false
	}
	profileKey := strings.TrimSpace(r.URL.Query().Get("profile_key"))
	if profileKey != "" {
		server = profileKey + "::" + server
	}
	return workers.Key{Login: login, Server: server}, true
}

func requestWorkerKey(r *http.Request, key workers.Key) workers.Key {
	return workers.Key{
		Login:  key.Login,
		Server: strings.TrimSpace(r.URL.Query().Get("server")),
	}
}

func scopedSessionKey(r *http.Request, worker *workers.Worker) workers.Key {
	key := worker.Status().Key
	if profileKey := strings.TrimSpace(r.URL.Query().Get("profile_key")); profileKey != "" {
		key.Server = profileKey + "::" + key.Server
	}
	return key
}

func toSessionResponse(status workers.Status) sessionResponse {
	server := status.Key.Server
	if _, actualServer, ok := strings.Cut(server, "::"); ok {
		server = actualServer
	}
	result := sessionResponse{
		Login:      status.Key.Login,
		Server:     server,
		State:      status.State.String(),
		Since:      status.Since,
		Reconnects: status.Reconnects,
		HasError:   status.LastError != "",
	}
	if status.LastError != "" {
		result.ErrorCode, result.ErrorMessage = connectionDiagnostic(errors.New(status.LastError))
	}
	if !status.ConnectedSince.IsZero() {
		connectedSince := status.ConnectedSince
		result.ConnectedSince = &connectedSince
	}
	return result
}

func requestContext(r *http.Request) (context.Context, context.CancelFunc) {
	return context.WithTimeout(r.Context(), requestTimeout)
}

func decodeJSON(w http.ResponseWriter, r *http.Request, target any) error {
	r.Body = http.MaxBytesReader(w, r.Body, maxRequestBody)
	decoder := json.NewDecoder(r.Body)
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return err
	}
	var extra any
	if err := decoder.Decode(&extra); !errors.Is(err, io.EOF) {
		if err == nil {
			return errors.New("multiple JSON values")
		}
		return err
	}
	return nil
}

func isBodyTooLarge(err error) bool {
	var maxBytesError *http.MaxBytesError
	return errors.As(err, &maxBytesError)
}

func parseTime(value string) (time.Time, error) {
	if strings.TrimSpace(value) == "" {
		return time.Time{}, nil
	}
	parsed, err := time.Parse(time.RFC3339, value)
	if err != nil {
		return time.Time{}, err
	}
	return parsed.UTC(), nil
}

func timeframeValue(value string) (mtapi.Timeframe, bool) {
	switch strings.ToUpper(strings.TrimSpace(value)) {
	case "M1":
		return mtapi.TFM1, true
	case "M5":
		return mtapi.TFM5, true
	case "M15":
		return mtapi.TFM15, true
	case "M30":
		return mtapi.TFM30, true
	case "H1":
		return mtapi.TFH1, true
	case "H4":
		return mtapi.TFH4, true
	case "D1":
		return mtapi.TFD1, true
	case "W1":
		return mtapi.TFW1, true
	case "MN1":
		return mtapi.TFMN1, true
	default:
		return 0, false
	}
}

func sideName(value int) string {
	switch value {
	case mtapi.TypeBuy:
		return "buy"
	case mtapi.TypeSell:
		return "sell"
	default:
		return fmt.Sprintf("type_%d", value)
	}
}

func orderTypeName(value int) string {
	switch value {
	case mtapi.TypeBuyLimit:
		return "buy_limit"
	case mtapi.TypeSellLimit:
		return "sell_limit"
	case mtapi.TypeBuyStop:
		return "buy_stop"
	case mtapi.TypeSellStop:
		return "sell_stop"
	case mtapi.TypeBuyStopLimit:
		return "buy_stop_limit"
	case mtapi.TypeSellStopLimit:
		return "sell_stop_limit"
	default:
		return fmt.Sprintf("type_%d", value)
	}
}

func dealEntryName(value int) string {
	switch value {
	case mtapi.DealEntryIn:
		return "in"
	case mtapi.DealEntryOut:
		return "out"
	default:
		return fmt.Sprintf("entry_%d", value)
	}
}

func connectionDiagnostic(err error) (string, string) {
	if errors.Is(err, mtapi.ErrServerNotFound) {
		return "server_not_found", "Торговый сервер не найден в каталоге MT5."
	}
	if errors.Is(err, mtapi.ErrAuth) {
		return "broker_auth_failed", "Брокер отклонил авторизацию. Проверьте логин и пароль MT5."
	}
	if errors.Is(err, mtapi.ErrTimeout) {
		return "broker_timeout", "Истекло время ожидания ответа торгового сервера."
	}
	message := strings.ToLower(err.Error())
	switch {
	case strings.Contains(message, "authentication failed"):
		return "broker_auth_failed", "Брокер отклонил авторизацию. Проверьте логин и пароль MT5."
	case strings.Contains(message, "server not found"):
		return "server_not_found", "Торговый сервер не найден в каталоге MT5."
	case strings.Contains(message, "operation timed out"):
		return "broker_timeout", "Истекло время ожидания ответа торгового сервера."
	case strings.Contains(message, "tls:"), strings.Contains(message, "tls handshake"), strings.Contains(message, "x509:"), strings.Contains(message, "certificate"):
		return "tls_error", "Ошибка TLS: не удалось проверить защищённое соединение с сервером."
	case strings.Contains(message, "lookup "), strings.Contains(message, "no such host"), strings.Contains(message, "dns"):
		return "dns_error", "Не удалось разрешить DNS-имя узла торгового сервера."
	case isNetworkTimeout(err), strings.Contains(message, "i/o timeout"):
		return "broker_timeout", "Истекло время ожидания сетевого ответа торгового сервера."
	case strings.Contains(message, "dial tcp"), strings.Contains(message, "connection refused"), strings.Contains(message, "network is unreachable"), strings.Contains(message, "no route to host"):
		return "tcp_error", "Не удалось установить TCP-соединение с узлом торгового сервера."
	case errors.Is(err, mtapi.ErrConnection):
		return "broker_connection_failed", "Транспортное соединение с торговым сервером MT5 прервано."
	default:
		return "broker_connection_failed", "Не удалось установить соединение с торговым сервером MT5."
	}
}

func isNetworkTimeout(err error) bool {
	var networkError net.Error
	return errors.As(err, &networkError) && networkError.Timeout()
}

func writeBrokerError(w http.ResponseWriter, err error) {
	if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, mtapi.ErrTimeout) {
		writeError(w, http.StatusGatewayTimeout, "broker_timeout", "broker request timed out")
		return
	}
	writeError(w, http.StatusBadGateway, "broker_request_failed", "broker request failed")
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, errorResponse{
		Error: apiError{Code: code, Message: message},
	})
}

func writeJSON(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}

func configuredMT5Host() string {
	return strings.TrimSpace(os.Getenv("MT5_WS_HOST"))
}

func newTLSConfig(serverName string, insecureSkipVerify bool) *tls.Config {
	return &tls.Config{
		MinVersion:         tls.VersionTLS12,
		ServerName:         serverName,
		InsecureSkipVerify: insecureSkipVerify,
	}
}

func configuredMT5ServerTimeOffset() (time.Duration, error) {
	raw := strings.TrimSpace(os.Getenv("MT5_SERVER_TIME_OFFSET"))
	if raw == "" {
		return 0, nil
	}
	offset, err := time.ParseDuration(raw)
	if err != nil {
		return 0, fmt.Errorf("must be a Go duration such as 3h: %w", err)
	}
	if offset < -14*time.Hour || offset > 14*time.Hour {
		return 0, errors.New("must be between -14h and 14h")
	}
	return offset, nil
}

func utcToBrokerServerTime(value time.Time, offset time.Duration) time.Time {
	if value.IsZero() {
		return value
	}
	return value.Add(offset)
}

func brokerServerTimeToUTC(value time.Time, offset time.Duration) time.Time {
	if value.IsZero() {
		return value
	}
	return value.Add(-offset).UTC()
}
