<script lang="ts">
  import { onMount } from "svelte";

  const MARKET_BARS_LIMIT = 500;
  const DEFAULT_MARKET_SYMBOLS = ["EURUSD", "GBPUSD", "XAUUSD"];
  const TIMEFRAME_SECONDS: Record<string, number> = {
    M1: 60,
    M5: 300,
    M15: 900,
    M30: 1800,
    H1: 3600,
    H4: 14400,
    D1: 86400,
  };
  const CHART_PLOT_LEFT = 16;
  const CHART_PLOT_RIGHT = 988;
  const CHART_PLOT_TOP = 31;
  const CHART_PLOT_BOTTOM = 238;
  const CHART_BASE_BAR_SPACING = 6;

  type ServiceStatus = "checking" | "online" | "error";
  type AccountStatus = "loading" | "ready" | "auth" | "error";
  type AuthState = "checking" | "anonymous" | "authenticated";
  type AuthMode = "login" | "register";

  type CurrentUser = {
    id: string;
    username: string;
    date_joined: string;
    is_staff: boolean;
  };

  type UserPreferences = {
    default_timeframe: string;
    default_chart_type: ChartType;
    show_market_watch: boolean;
  };

  type AppPage = "terminal" | "profile" | "advisors";

  type BrokerServerOption = {
    id: string;
    name: string;
    is_demo: boolean;
    is_default: boolean;
    tls_configured: boolean;
  };

  type Broker = {
    id: string;
    slug: string;
    name: string;
    adapter_key: string;
    web_terminal_url: string;
    capabilities: Record<string, boolean>;
    servers: BrokerServerOption[];
  };

  type Account = {
    id: string;
    name: string;
    environment: string;
    external_id: string;
    server: string;
    currency: string;
    leverage: number | null;
    connection_status: string;
    credentials_configured: boolean;
    broker: {
      name: string;
      slug: string;
      adapter_key: string;
      capabilities: Record<string, boolean>;
    };
    snapshot: {
      balance: string;
      equity: string;
      margin: string;
      free_margin: string | null;
      currency: string;
      observed_at: string;
      source: string;
    } | null;
  };

  type Quote = {
    id: string;
    symbol: string;
    source: string;
    bid: string;
    ask: string;
    observed_at: string;
    daily_change?: string | null;
    daily_change_percent?: string | null;
  };

  type QuoteDirection = "up" | "down" | "";
  type QuotePriceDirections = {
    bid: QuoteDirection;
    ask: QuoteDirection;
  };

  type Instrument = {
    id: string;
    symbol: string;
    canonical_symbol: string;
    display_name: string;
    group_path: string;
    digits: number;
    point: string | null;
    tick_size: string | null;
    contract_size: string | null;
    min_volume: string | null;
    max_volume: string | null;
    volume_step: string | null;
  };

  type Position = {
    id: string;
    external_id: string;
    symbol: string;
    side: string;
    status: "open" | "unknown";
    volume: string;
    open_price: string;
    stop_loss: string | null;
    take_profit: string | null;
    profit: string;
    swap: string;
    commission: string;
    opened_at: string;
  };

  type Order = {
    id: string;
    external_id: string;
    symbol: string;
    side: string;
    order_type: string;
    status: string;
    volume: string;
    price: string;
    stop_loss: string | null;
    take_profit: string | null;
    created_at_broker: string | null;
    rejection_reason: string;
  };

  type Deal = {
    id: string;
    external_id: string;
    symbol: string;
    side: string;
    entry_type: string;
    volume: string;
    price: string;
    profit: string;
    commission: string;
    swap: string;
    executed_at: string;
  };

  type Bar = {
    time: string;
    open: string;
    high: string;
    low: string;
    close: string;
    volume: string;
  };

  type AccountTerminalPreferencesPayload = {
    account_id: string;
    active_symbols: string[] | null;
  };

  type ListPayload<T> = {
    source: string;
    updated_at: string;
    results: T[];
  };

  type RiskProfile = {
    trading_enabled: boolean;
    is_halted: boolean;
    halt_reason: string;
    max_order_volume: string;
    max_open_positions: number;
    max_spread_points: number;
    max_quote_age_seconds: number;
    allowed_symbols: string[];
    max_daily_loss: string;
    max_drawdown_percent: string;
    require_stop_loss: boolean;
    require_take_profit: boolean;
  };

  type JournalEvent = {
    id: string;
    occurred_at: string;
    received_at: string;
    level: "debug" | "info" | "warning" | "error" | "critical";
    subsystem: "system" | "network" | "trade" | "gateway" | "advisor";
    source: string;
    source_event_id: string;
    source_ref: string;
    code: string;
    message: string;
    correlation_id: string;
    metadata: Record<string, unknown>;
  };

  type JournalListPayload = {
    next: string | null;
    previous: string | null;
    results: JournalEvent[];
  };

  type CandleShape = {
    time: string;
    x: number;
    highY: number;
    lowY: number;
    bodyY: number;
    bodyHeight: number;
    width: number;
    bullish: boolean;
  };

  type ChartPriceTick = {
    y: number;
    label: string;
  };

  type ChartTimeTick = {
    x: number;
    label: string;
    kind: "date" | "time";
  };

  type LivePositionProfit = {
    ticket: number;
    profit: number;
  };

  type LiveQuote = {
    symbol: string;
    bid: number;
    ask: number;
    time: string;
    server_time_offset_seconds?: number;
    positions?: LivePositionProfit[];
  };

  type MarketStreamState = "idle" | "connecting" | "live" | "reconnecting" | "unavailable" | "error";
  type ChartType = "candles" | "line" | "bars";
  type TerminalPanel = "trade" | "history" | "journal" | "advisor";
  type AdvisorParameterDefinition = {
    type: "integer" | "number" | "string" | "boolean" | "choice";
    default: string | number | boolean;
    label?: string;
    description?: string;
    minimum?: number;
    maximum?: number;
    step?: number;
    min_length?: number;
    max_length?: number;
    choices?: string[];
  };

  type AdvisorLibraryItem = {
    id: string;
    name: string;
    version: string;
    sha256: string;
    size_bytes: number;
    parameter_schema: Record<string, AdvisorParameterDefinition>;
    created_at: string;
  };

  type AdvisorInstanceItem = {
    id: string;
    name: string;
    advisor_script_id: string;
    advisor_name: string;
    advisor_version: string;
    parameters: Record<string, string | number | boolean>;
    parameter_schema: Record<string, AdvisorParameterDefinition>;
    created_at: string;
    updated_at: string;
  };
  type AdvisorRunItem = {
    id: string;
    advisor_instance_id: string;
    account_id: string;
    instrument_id: string;
    symbol: string;
    timeframe: string;
    status: "created" | "queued" | "starting" | "running" | "stopping" | "stopped" | "failed";
    desired_state: "running" | "stopped";
    restart_requested: boolean;
    generation: number;
    heartbeat_at: string | null;
    lease_expires_at: string | null;
    last_error_code: string;
    last_error_message: string;
    name: string;
    advisor_name: string;
    account_name: string;
    account_environment: "demo" | "real";
    created_at: string;
    updated_at: string;
  };
  type AdvisorLogItem = {
    id: string;
    advisor_instance_id: string | null;
    advisor_name: string;
    run_id: string | null;
    run_name: string;
    symbol: string;
    timeframe: string;
    generation: number;
    level: "debug" | "info" | "warning" | "error";
    message: string;
    created_at: string;
  };
  type TerminalChartTab = {
    id: string;
    symbol: string;
    timeframe: string;
    chartType: ChartType;
    scale: number;
    advisorInstanceId: string | null;
    autoEnabled: boolean;
  };

  let apiStatus = $state<ServiceStatus>("checking");
  let databaseStatus = $state<ServiceStatus>("checking");
  let gatewayStatus = $state<ServiceStatus>("checking");
  let accountStatus = $state<AccountStatus>("loading");
  let authState = $state<AuthState>("checking");
  let authMode = $state<AuthMode>("login");
  let currentUser = $state<CurrentUser | null>(null);
  let activePage = $state<AppPage>("terminal");
  let userPreferences = $state<UserPreferences>({
    default_timeframe: "M5",
    default_chart_type: "candles",
    show_market_watch: true,
  });
  let settingsLoading = $state(false);
  let settingsSaving = $state(false);
  let marketWatchVisibilitySaving = $state(false);
  let settingsError = $state("");
  let settingsMessage = $state("");
  let authUsername = $state("");
  let authPassword = $state("");
  let authPasswordConfirm = $state("");
  let authError = $state("");
  let authMessage = $state("");
  let authSubmitting = $state(false);
  let logoutError = $state("");
  let accounts = $state<Account[]>([]);
  let quotes = $state<Quote[]>([]);
  let quoteDirectionsBySymbol = $state<Record<string, QuotePriceDirections>>({});
  let instruments = $state<Instrument[]>([]);
  let activeSymbolsByAccount = $state<Record<string, string[]>>({});
  let marketPreferencesSaving = $state(false);
  let symbolSearch = $state("");
  let symbolSearchOpen = $state(false);
  let collapsedSymbolGroups = $state<Record<string, boolean>>({});
  let positions = $state<Position[]>([]);
  let positionsError = $state("");
  let positionsUpdatedAt = $state("");
  let positionsRequestVersion = 0;
  let marketBarsRequestVersion = 0;
  let orders = $state<Order[]>([]);
  let deals = $state<Deal[]>([]);
  let bars = $state<Bar[]>([]);
  let barsContext = $state<{ accountId: string; symbol: string; timeframe: string } | null>(null);
  let riskProfile = $state<RiskProfile | null>(null);
  let tradeVolume = $state("0.10");
  let tradeStopLoss = $state("");
  let tradeTakeProfit = $state("");
  let newOrderOpen = $state(false);
  let newOrderType = $state("market");
  let newOrderPrice = $state("");
  let newOrderComment = $state("");
  let pendingSide = $state("buy");
  let pendingOrderType = $state("limit");
  let pendingOrderPrice = $state("");
  let editingOrderId = $state("");
  let editingOrderVolume = $state("");
  let editingOrderPrice = $state("");
  let editingOrderStopLoss = $state("");
  let editingOrderTakeProfit = $state("");
  let editingPositionId = $state("");
  let editingPositionStopLoss = $state("");
  let editingPositionTakeProfit = $state("");
  let initialPositionStopLoss = "";
  let initialPositionTakeProfit = "";
  let tradeSubmitting = $state(false);
  let tradePendingKey = "";
  let tradePendingFingerprint = "";
  let tradeError = $state("");
  let tradeMessage = $state("");
  let selectedAccountId = $state("");
  let selectedSymbol = $state("");
  let timeframe = $state("M5");
  let chartType = $state<ChartType>("candles");
  let chartScale = $state(1);
  let chartTabs = $state<TerminalChartTab[]>([]);
  let activeChartId = $state("");
  let advisorScripts = $state<AdvisorLibraryItem[]>([]);
  let advisorInstances = $state<AdvisorInstanceItem[]>([]);
  let advisorRuns = $state<AdvisorRunItem[]>([]);
  let advisorLogs = $state<AdvisorLogItem[]>([]);
  let advisorLogNext = $state<string | null>(null);
  let advisorLogLoading = $state(false);
  let advisorLogLoadingMore = $state(false);
  let advisorLogError = $state("");
  let advisorLogLevelFilter = $state("");
  let advisorLogInstanceFilter = $state("");
  let advisorLogRequestVersion = 0;
  let advisorRunBusy = $state(false);
  let advisorRunError = $state("");
  let advisorPageTab = $state<"library" | "instances">("library");
  let advisorAssignmentOpen = $state(false);
  let advisorScriptPickerOpen = $state(false);
  let advisorInstanceTargetChartId = $state("");
  let advisorAddOpen = $state(false);
  let advisorInstanceDialogOpen = $state(false);
  let advisorInstanceSaving = $state(false);
  let advisorInstanceError = $state("");
  let advisorInstanceEditId = $state("");
  let advisorInstanceScriptId = $state("");
  let advisorInstanceName = $state("");
  let advisorInstanceParameters = $state<Record<string, string | number | boolean>>({});
  let advisorLibraryLoading = $state(false);
  let advisorLibrarySaving = $state(false);
  let advisorLibraryError = $state("");
  let advisorSelectedId = $state("");
  let advisorFileInput = $state<HTMLInputElement | null>(null);
  let deletingAdvisorId = $state("");
  let activePanel = $state<TerminalPanel>("trade");
  let journalEvents = $state<JournalEvent[]>([]);
  let journalNext = $state<string | null>(null);
  let journalLoading = $state(false);
  let journalLoadingMore = $state(false);
  let journalError = $state("");
  let journalLevelFilter = $state("");
  let journalSubsystemFilter = $state("");
  let journalFromDate = $state("");
  let journalToDate = $state("");
  let journalRequestVersion = 0;
  let journalExpanded = false;
  let showMarketWatch = $state(true);
  let startDate = $state(new Date().toISOString().slice(0, 10));
  let endDate = $state(new Date().toISOString().slice(0, 10));
  let quoteUpdatedAt = $state("");
  let barsSource = $state("");
  let barsSynthetic = $state(false);
  let barsUpdatedAt = $state("");
  let creatingDemo = $state(false);
  let showMT5Form = $state(false);
  let showAccountSettings = $state(false);
  let showDeleteAccountConfirm = $state(false);
  let deletingAccount = $state(false);
  let deleteAccountError = $state("");
  let creatingMT5 = $state(false);
  let connectingAccountId = $state("");
  let mt5Brokers = $state<Broker[]>([]);
  let mt5BrokersLoading = $state(false);
  let mt5BrokersLoaded = $state(false);
  let mt5BrokersError = $state("");
  let mt5BrokerInput = $state("");
  let mt5ServerId = $state("");
  let mt5Login = $state("");
  let mt5Password = $state("");
  let accountMessage = $state("");
  let monitorLoading = $state(false);
  let accountError = $state("");
  let marketError = $state("");
  let marketStreamState = $state<MarketStreamState>("idle");
  let marketStreamSocket: WebSocket | null = null;
  let marketStreamRetryTimer: number | null = null;
  let marketStreamGeneration = 0;
  let marketStreamRetryAttempt = 0;
  let marketStreamNeedsSnapshot = false;
  let latestLiveQuote = $state<LiveQuote | null>(null);

  function mt5BrokerOptionLabel(broker: Broker): string {
    return `${broker.name} (${broker.slug})`;
  }

  const availableBrokers = $derived(
    [...new Map(accounts.map((account) => [account.broker.slug, account.broker] as const)).values()],
  );
  const mt5BrokerOptions = $derived(
    [...mt5Brokers.filter((broker) => broker.adapter_key === "mt5")].sort(
      (left, right) => left.name.localeCompare(right.name, "ru")
        || left.slug.localeCompare(right.slug, "ru"),
    ),
  );
  const selectedMT5Broker = $derived(
    mt5BrokerOptions.find(
      (broker) => mt5BrokerOptionLabel(broker).toLocaleLowerCase("ru")
        === mt5BrokerInput.trim().toLocaleLowerCase("ru"),
    ),
  );
  const mt5ServerOptions = $derived(selectedMT5Broker?.servers ?? []);
  const selectedMT5Server = $derived(
    mt5ServerOptions.find((server) => server.id === mt5ServerId),
  );
  const activeAccount = $derived(accounts.find((account) => account.id === selectedAccountId));
  const activeChartTab = $derived(chartTabs.find((tab) => tab.id === activeChartId) ?? null);
  const activeAdvisor = $derived(
    advisorInstances.find((instance) => instance.id === activeChartTab?.advisorInstanceId) ?? null,
  );
  const matchingAdvisorRun = $derived.by(() => advisorRuns
    .filter((run) => (
      run.advisor_instance_id === activeChartTab?.advisorInstanceId
      && run.account_id === selectedAccountId
      && run.instrument_id === selectedInstrument?.id
      && run.timeframe === timeframe
    ))
    .sort((left, right) => right.created_at.localeCompare(left.created_at))[0] ?? null);
  const activeAdvisorRun = $derived(
    matchingAdvisorRun && ["queued", "starting", "running", "stopping"].includes(matchingAdvisorRun.status)
      ? matchingAdvisorRun
      : null,
  );
  const selectedAdvisorInstanceScript = $derived(
    advisorScripts.find((advisor) => advisor.id === advisorInstanceScriptId) ?? null,
  );
  const advisorInstanceSchemaEntries = $derived(
    Object.entries(selectedAdvisorInstanceScript?.parameter_schema ?? {}) as [
      string,
      AdvisorParameterDefinition,
    ][],
  );
  const selectedInstrument = $derived(
    instruments.find((item) => item.symbol === selectedSymbol),
  );
  const selectedQuote = $derived(
    quotes.find((item) => item.symbol === selectedSymbol),
  );
  const newOrderDisabled = $derived(
    !selectedAccountId
    || !selectedSymbol
    || !selectedQuote
    || riskProfile === null
    || !riskProfile.trading_enabled
    || riskProfile.is_halted
    || tradeSubmitting,
  );
  const activeSymbols = $derived(activeSymbolsByAccount[selectedAccountId] ?? []);
  const liveStreamSymbols = $derived.by(() => {
    const positionSymbols = positions
      .filter((position) => position.status === "open")
      .map((position) => position.symbol);
    const requestedSymbols = activeSymbols.length > 0 ? activeSymbols : positionSymbols;
    return [...new Set(requestedSymbols)].slice(0, 100);
  });
  const activeWatchRows = $derived(activeSymbols.map((symbol) => ({
    symbol,
    quote: quotes.find((item) => item.symbol === symbol),
  })));
  const groupedInstruments = $derived.by(() => {
    const groups = new Map<string, Instrument[]>();
    const query = symbolSearch.trim().toLocaleLowerCase();
    for (const instrument of instruments) {
      const searchable = [instrument.symbol, instrument.canonical_symbol, instrument.display_name, instrument.group_path]
        .join(" ").toLocaleLowerCase();
      if (query && !searchable.includes(query)) continue;
      const segments = instrument.group_path.split(/[\\/]+/).filter(Boolean);
      if (segments.length && segments[segments.length - 1].toUpperCase() === instrument.symbol.toUpperCase()) segments.pop();
      const group = segments.join(" / ") || "Other";
      const items = groups.get(group) ?? [];
      items.push(instrument);
      groups.set(group, items);
    }
    return [...groups.entries()]
      .sort(([left], [right]) => left.localeCompare(right))
      .map(([groupPath, items]) => ({
        path: groupPath,
        instruments: items.sort((left, right) => left.symbol.localeCompare(right.symbol)),
      }));
  });
  const brokerAccounts = $derived(
    activeAccount
      ? accounts.filter((account) => account.broker.slug === activeAccount.broker.slug)
      : accounts,
  );

  const filteredPositions = $derived(positions);
  const filteredOrders = $derived(
    selectedSymbol ? orders.filter((item) => item.symbol === selectedSymbol) : orders,
  );
  const filteredDeals = $derived.by(() => {
    const lowerBound = startDate
      ? Date.parse(`${startDate}T00:00:00.000Z`)
      : Number.NEGATIVE_INFINITY;
    const upperBound = endDate
      ? Date.parse(`${endDate}T00:00:00.000Z`) + 24 * 60 * 60 * 1000
      : Number.POSITIVE_INFINITY;

    return deals.filter((deal) => {
      const timestamp = new Date(deal.executed_at).getTime();
      const matchesSymbol = !selectedSymbol || deal.symbol === selectedSymbol;
      return matchesSymbol && timestamp >= lowerBound && timestamp < upperBound;
    });
  });

  const chartVisibleBarCount = $derived(Math.max(
    1,
    Math.floor(
      (CHART_PLOT_RIGHT - CHART_PLOT_LEFT) / (CHART_BASE_BAR_SPACING * chartScale),
    ),
  ));
  const chartBarsMatchSelection = $derived(
    barsContext !== null
    && barsContext.accountId === selectedAccountId
    && barsContext.symbol === selectedSymbol
    && barsContext.timeframe === timeframe,
  );
  const chartVisibleBars = $derived(
    chartBarsMatchSelection ? bars.slice(-chartVisibleBarCount) : [],
  );
  const chartLivePrice = $derived.by(() => {
    if (marketStreamState !== "live" || latestLiveQuote?.symbol !== selectedSymbol) return null;
    const price = Number(latestLiveQuote.bid);
    return Number.isFinite(price) && price > 0 ? price : null;
  });
  const chartLastBar = $derived(
    chartVisibleBars[chartVisibleBars.length - 1] ?? null,
  );
  const chartOHLC = $derived.by(() => {
    if (!chartLastBar || chartLivePrice === null) return null;
    return {
      open: formatChartPrice(chartLastBar.open),
      high: formatChartPrice(chartLastBar.high),
      low: formatChartPrice(chartLastBar.low),
      close: formatChartPrice(chartLastBar.close),
    };
  });

  const chartPriceScale = $derived.by(() => {
    if (!chartVisibleBars.length) return { minimum: 0, maximum: 1, step: 1, digits: 5 };

    const values = chartVisibleBars.flatMap((bar) => [
      Number(bar.high),
      Number(bar.low),
      Number(bar.open),
      Number(bar.close),
    ]);
    if (chartLivePrice !== null) values.push(chartLivePrice);
    const rawMinimum = Math.min(...values);
    const rawMaximum = Math.max(...values);
    const digits = Math.max(
      0,
      Math.min(8, instruments.find((item) => item.symbol === selectedSymbol)?.digits ?? 5),
    );
    const targetStep = Math.max(rawMaximum - rawMinimum, 10 ** -digits * 10) / 4;
    const magnitude = 10 ** Math.floor(Math.log10(targetStep));
    const normalizedStep = targetStep / magnitude;
    const multiplier = [1, 2, 2.5, 5, 10].find((value) => value >= normalizedStep) ?? 10;
    const step = multiplier * magnitude;

    return {
      minimum: Math.floor(rawMinimum / step) * step - step,
      maximum: Math.ceil(rawMaximum / step) * step + step,
      step,
      digits,
    };
  });

  const chartPriceTicks = $derived.by((): ChartPriceTick[] => {
    if (!chartVisibleBars.length) return [];

    const { minimum, maximum, step, digits } = chartPriceScale;
    const ticks: ChartPriceTick[] = [];
    const firstPrice = Math.ceil(minimum / step - 1e-9) * step;

    for (let price = firstPrice; price < maximum - step * 1e-9; price += step) {
      const y = CHART_PLOT_BOTTOM
        - ((price - minimum) / (maximum - minimum)) * (CHART_PLOT_BOTTOM - CHART_PLOT_TOP);
      ticks.push({ y, label: price.toFixed(digits) });
    }

    return ticks;
  });

  const chartLivePriceY = $derived.by(() => {
    if (chartLivePrice === null || !chartVisibleBars.length) return null;
    const { minimum, maximum } = chartPriceScale;
    return CHART_PLOT_BOTTOM
      - ((chartLivePrice - minimum) / (maximum - minimum))
      * (CHART_PLOT_BOTTOM - CHART_PLOT_TOP);
  });

  const chartCandles = $derived.by((): CandleShape[] => {
    if (!chartVisibleBars.length) return [];

    const { minimum, maximum } = chartPriceScale;
    const chartHeight = CHART_PLOT_BOTTOM - CHART_PLOT_TOP;
    const priceY = (value: string): number =>
      CHART_PLOT_BOTTOM - ((Number(value) - minimum) / (maximum - minimum)) * chartHeight;
    const slotWidth = (CHART_PLOT_RIGHT - CHART_PLOT_LEFT) / chartVisibleBarCount;
    const firstBarOffset = chartVisibleBarCount - chartVisibleBars.length;

    return chartVisibleBars.map((bar, index) => {
      const openY = priceY(bar.open);
      const closeY = priceY(bar.close);
      return {
        time: bar.time,
        x: CHART_PLOT_LEFT + (firstBarOffset + index + 0.5) * slotWidth,
        highY: priceY(bar.high),
        lowY: priceY(bar.low),
        bodyY: Math.min(openY, closeY),
        bodyHeight: Math.max(2, Math.abs(openY - closeY)),
        width: Math.max(1, slotWidth * 0.62),
        bullish: Number(bar.close) >= Number(bar.open),
      };
    });
  });

  const chartTimeTicks = $derived.by((): ChartTimeTick[] => {
    if (!chartVisibleBars.length) return [];

    const slotWidth = (CHART_PLOT_RIGHT - CHART_PLOT_LEFT) / chartVisibleBarCount;
    const firstBarOffset = chartVisibleBarCount - chartVisibleBars.length;
    const minimumGap = 84;
    const barStep = Math.max(1, Math.ceil(minimumGap / slotWidth));
    const ticks: ChartTimeTick[] = [];
    let previousDay = "";

    chartVisibleBars.forEach((bar, index) => {
      const date = new Date(bar.time);
      if (!Number.isFinite(date.getTime())) return;

      const day = `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
      const isNewDay = day !== previousDay;
      previousDay = day;

      if (!isNewDay && index % barStep !== 0) return;

      const x = CHART_PLOT_LEFT + (firstBarOffset + index + 0.5) * slotWidth;
      const previousTick = ticks[ticks.length - 1];
      if (previousTick && x - previousTick.x < minimumGap) {
        if (isNewDay && previousTick.kind === "time") ticks.pop();
        else return;
      }

      const showDate = isNewDay || timeframe === "D1";
      ticks.push({
        x,
        label: showDate
          ? date.toLocaleDateString("en-US", { month: "short", day: "numeric" })
          : date.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false }),
        kind: showDate ? "date" : "time",
      });
    });

    return ticks;
  });

  const chartLinePoints = $derived(
    chartCandles
      .map((candle) => {
        const closeY = candle.bullish
          ? candle.bodyY
          : candle.bodyY + candle.bodyHeight;
        return `${candle.x},${closeY}`;
      })
      .join(" "),
  );

  function formatChartPrice(value: string): string {
    const normalized = value.trim();
    if (!/^-?\d+(?:\.\d+)?$/.test(normalized)) return "—";
    if (!normalized.includes(".")) return normalized;
    return normalized.replace(/0+$/, "").replace(/\.$/, "");
  }

  function getStatusClass(status: ServiceStatus): string {
    if (status === "online") return "online";
    if (status === "error") return "error";
    return "";
  }

  async function describeFailedResponse(response: Response, label: string): Promise<string> {
    const payload = await response.clone().json().catch(() => null);
    const detail = payload
      && typeof payload === "object"
      && "detail" in payload
      && typeof payload.detail === "string"
      ? payload.detail.replace(/\s+/g, " ").trim().slice(0, 160)
      : "";

    return `${label}: HTTP ${response.status}${detail ? ` — ${detail}` : ""}`;
  }

  function formatDecimal(value: string | null | undefined): string {
    if (value === null || value === undefined || value === "") return "—";
    const normalized = value.trim();
    const match = /^(-?\d+)(?:\.(\d+))?$/.exec(normalized);
    if (!match) {
      const number = Number(normalized);
      if (!Number.isFinite(number)) return normalized;
      return new Intl.NumberFormat("ru-RU", {
        useGrouping: false,
        maximumFractionDigits: 10,
      }).format(number);
    }

    const integer = new Intl.NumberFormat("ru-RU", {
      useGrouping: false,
      maximumFractionDigits: 0,
    }).format(Number(match[1]));
    const fraction = (match[2] ?? "").replace(/0+$/, "");
    return fraction ? `${integer},${fraction}` : integer;
  }

  function formatMoney(value: string | null | undefined, currency = "USD"): string {
    if (value === null || value === undefined) return "—";
    return new Intl.NumberFormat("ru-RU", {
      style: "currency",
      currency,
      maximumFractionDigits: 2,
    }).format(Number(value));
  }

  function formatDateTime(value: string | null | undefined): string {
    return value ? new Date(value).toLocaleString("ru-RU") : "—";
  }

  function formatSide(side: string): string {
    return side === "buy" ? "Покупка" : "Продажа";
  }

  function formatOrderType(value: string): string {
    const labels: Record<string, string> = {
      limit: "Limit",
      stop: "Stop",
      stop_limit: "Stop Limit",
    };
    return labels[value] ?? value;
  }

  function formatStatus(value: string): string {
    const labels: Record<string, string> = {
      pending: "Ожидает",
      triggered: "Исполнен",
      cancelled: "Отменён",
      rejected: "Отклонён",
    };
    return labels[value] ?? value;
  }

  function formatEntryType(value: string): string {
    const labels: Record<string, string> = {
      in: "Вход",
      out: "Выход",
      inout: "Разворот",
    };
    return labels[value] ?? value;
  }

  function readCookie(name: string): string {
    const prefix = `${name}=`;
    const entry = document.cookie.split("; ").find((item) => item.startsWith(prefix));
    return entry ? decodeURIComponent(entry.slice(prefix.length)) : "";
  }

  function getMarketBarsStart(end: string): string {
    const intervalMs = (TIMEFRAME_SECONDS[timeframe] ?? 60) * 1000;
    const alignedEnd = Math.floor(Date.parse(end) / intervalMs) * intervalMs;
    const startTimestamp = alignedEnd - (MARKET_BARS_LIMIT - 1) * intervalMs;
    return new Date(startTimestamp).toISOString();
  }

  async function loadMarketBars(accountId: string): Promise<void> {
    const requestVersion = ++marketBarsRequestVersion;
    const symbol = selectedSymbol;
    const selectedTimeframe = timeframe;
    const isCurrentRequest = (): boolean =>
      requestVersion === marketBarsRequestVersion
      && selectedAccountId === accountId
      && selectedSymbol === symbol
      && timeframe === selectedTimeframe;

    marketError = "";
    if (!symbol) {
      bars = [];
      barsContext = null;
      barsSource = "";
      barsUpdatedAt = "";
      return;
    }

    const rangeEnd = new Date().toISOString();
    const rangeStart = getMarketBarsStart(rangeEnd);
    const query = new URLSearchParams({
      account_id: accountId,
      symbol,
      timeframe: selectedTimeframe,
      from: rangeStart,
      to: rangeEnd,
      limit: String(MARKET_BARS_LIMIT),
    });

    try {
      const response = await fetch(`/api/v1/market/bars/?${query}`, {
        credentials: "same-origin",
      });
      const payload = await response.json();
      if (!isCurrentRequest()) return;
      if (!response.ok) {
        throw new Error(payload.detail ?? Object.values(payload).flat().join(" "));
      }

      bars = payload.results as Bar[];
      barsContext = { accountId, symbol, timeframe: selectedTimeframe };
      barsSource = payload.source as string;
      barsSynthetic = Boolean(payload.synthetic);
      barsUpdatedAt = payload.updated_at as string;
      if (latestLiveQuote?.symbol === symbol) applyLiveQuoteToBars(latestLiveQuote);
    } catch (error) {
      if (!isCurrentRequest()) return;
      bars = [];
      barsContext = null;
      barsSource = "";
      marketError = error instanceof Error
        ? error.message
        : "Не удалось загрузить исторические свечи.";
    }
  }

  async function keepMarketBarsActive(
    accountId: string,
    symbol: string,
    selectedTimeframe: string,
  ): Promise<void> {
    const csrfToken = readCookie("csrftoken") || await fetchCsrfToken();
    const response = await fetch("/api/v1/market/bars/activity/", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({
        account_id: accountId,
        symbol,
        timeframe: selectedTimeframe,
      }),
    });
    if (response.status === 401 || response.status === 403) expireSession();
  }

  function stopMarketStream(): void {
    marketStreamGeneration += 1;
    if (marketStreamRetryTimer !== null) {
      window.clearTimeout(marketStreamRetryTimer);
      marketStreamRetryTimer = null;
    }
    const socket = marketStreamSocket;
    marketStreamSocket = null;
    if (socket) {
      socket.onclose = null;
      socket.close();
    }
    marketStreamNeedsSnapshot = false;
    latestLiveQuote = null;
    marketStreamState = "idle";
  }

  function applyLiveQuoteToBars(quote: LiveQuote): void {
    if (
      barsContext === null
      || barsContext.accountId !== selectedAccountId
      || barsContext.symbol !== selectedSymbol
      || barsContext.timeframe !== timeframe
      || barsSynthetic
      || bars.length === 0
      || endDate < new Date().toISOString().slice(0, 10)
    ) {
      return;
    }

    const interval = TIMEFRAME_SECONDS[timeframe];
    const timestamp = Date.parse(quote.time);
    const bid = Number(quote.bid);
    if (!interval || !Number.isFinite(timestamp) || !Number.isFinite(bid) || bid <= 0) {
      return;
    }

    const offsetMs = (quote.server_time_offset_seconds ?? 0) * 1000;
    const shiftedTimestamp = timestamp + offsetMs;
    const bucket = Math.floor(shiftedTimestamp / (interval * 1000)) * interval * 1000 - offsetMs;
    const bucketTime = new Date(bucket).toISOString();
    const price = String(quote.bid);
    const last = bars[bars.length - 1];
    const lastTime = Date.parse(last.time);

    if (bucket < lastTime) return;

    if (bucket === lastTime) {
      bars = [
        ...bars.slice(0, -1),
        {
          ...last,
          high: String(Math.max(Number(last.high), bid)),
          low: String(Math.min(Number(last.low), bid)),
          close: price,
        },
      ];
      return;
    }

    bars = [
      ...bars,
      {
        time: bucketTime,
        open: price,
        high: price,
        low: price,
        close: price,
        volume: "",
      },
    ].slice(-500);
  }

  function startMarketStream(
    accountId: string,
    symbols: string[],
    watchSymbols: string[],
    adapterKey: string,
  ): void {
    stopMarketStream();
    const generation = marketStreamGeneration;
    if (!accountId || symbols.length === 0) return;
    if (adapterKey !== "mt5") { marketStreamState = "unavailable"; return; }
    marketStreamRetryAttempt = 0;
    marketStreamState = "connecting";
    const connect = (): void => {
      if (generation !== marketStreamGeneration) return;
      const scheme = window.location.protocol === "https:" ? "wss:" : "ws:";
      const url = new URL("/ws/v1/accounts/" + accountId + "/market/", scheme + "//" + window.location.host);
      url.searchParams.set("symbols", symbols.join(","));
      const socket = new WebSocket(url);
      marketStreamSocket = socket;
      socket.onmessage = (event: MessageEvent<string>) => {
        if (generation !== marketStreamGeneration) return;
        let message: { type?: string; status?: string; data?: LiveQuote };
        try { message = JSON.parse(event.data); } catch { return; }
        if (message.type === "market.status") {
          latestLiveQuote = null;
          if (message.status === "connected") {
            const recovering = marketStreamRetryAttempt > 0 || marketStreamNeedsSnapshot;
            marketStreamRetryAttempt = 0;
            marketStreamNeedsSnapshot = false;
            marketStreamState = "connecting";
            if (recovering) {
              void loadMarketBars(accountId);
              void loadPositions(accountId);
            }
          } else if (message.status === "reconnecting") {
            marketStreamNeedsSnapshot = true;
            marketStreamState = "reconnecting";
          } else if (message.status === "unavailable") marketStreamState = "unavailable";
          else if (message.status === "error") marketStreamState = "error";
          return;
        }
        if (message.type === "market.positions") {
          void loadPositions(accountId);
          marketStreamState = "live";
          return;
        }
        if (message.type !== "market.quote" || !message.data) return;
        const quote = message.data;
        const bid = Number(quote.bid);
        const ask = Number(quote.ask);
        const isWatchSymbol = watchSymbols.includes(quote.symbol);
        const positionUpdates = Array.isArray(quote.positions) ? quote.positions : [];
        if ((!isWatchSymbol && positionUpdates.length === 0)
          || !Number.isFinite(bid) || !Number.isFinite(ask)
          || bid <= 0 || ask <= 0 || ask < bid) return;
        if (positionUpdates.length > 0) {
          const profitByTicket = new Map(
            positionUpdates
              .filter((item) => Number.isFinite(item.ticket) && Number.isFinite(item.profit))
              .map((item) => [String(item.ticket), String(item.profit)] as const),
          );
          if (profitByTicket.size > 0) {
            positions = positions.map((position) => {
              const profit = profitByTicket.get(position.external_id);
              return profit === undefined ? position : { ...position, profit };
            });
          }
        }
        if (!isWatchSymbol) {
          marketStreamState = "live";
          return;
        }
        if (quote.symbol === selectedSymbol) latestLiveQuote = quote;
        const previousQuote = quotes.find((item) => item.symbol === quote.symbol);
        quoteDirectionsBySymbol = {
          ...quoteDirectionsBySymbol,
          [quote.symbol]: {
            bid: getQuoteDirection(previousQuote?.bid, String(bid)),
            ask: getQuoteDirection(previousQuote?.ask, String(ask)),
          },
        };
        const exists = Boolean(previousQuote);
        const updated: Quote = {
          id: quote.symbol, symbol: quote.symbol, source: "mt5",
          bid: String(bid), ask: String(ask), observed_at: quote.time,
        };
        quotes = exists
          ? quotes.map((item) => item.symbol === quote.symbol ? { ...item, ...updated } : item)
          : [...quotes, updated];
        quoteUpdatedAt = quote.time;
        marketStreamState = "live";
        if (quote.symbol === selectedSymbol) {
          barsUpdatedAt = quote.time;
          applyLiveQuoteToBars(quote);
        }
      };
      socket.onclose = (event: CloseEvent) => {
        if (generation !== marketStreamGeneration) return;
        marketStreamSocket = null;
        latestLiveQuote = null;
        if ([4401, 4404, 4406].includes(event.code)) { marketStreamState = "unavailable"; return; }
        marketStreamNeedsSnapshot = true;
        marketStreamState = "reconnecting";
        const delay = Math.min(1000 * (2 ** marketStreamRetryAttempt), 15000);
        marketStreamRetryAttempt += 1;
        marketStreamRetryTimer = window.setTimeout(connect, delay);
      };
      socket.onerror = () => socket.close();
    };
    connect();
  }

  function resolveActiveSymbols(accountId: string, available: Instrument[]): string[] {
    const availableSymbols = new Set(available.map((instrument) => instrument.symbol));
    const saved = activeSymbolsByAccount[accountId];
    if (Array.isArray(saved)) return saved.filter((symbol) => availableSymbols.has(symbol)).slice(0, 100);
    return DEFAULT_MARKET_SYMBOLS.flatMap((canonical) => {
      const matches = available.filter((instrument) => instrument.canonical_symbol.toUpperCase() === canonical);
      const selected = matches.find((instrument) => instrument.symbol.toUpperCase() === canonical) ?? matches[0];
      return selected ? [selected.symbol] : [];
    });
  }

  async function saveActiveSymbols(accountId: string, symbols: string[]): Promise<void> {
    await fetch("/api/v1/csrf/", { credentials: "same-origin" });
    const csrfToken = readCookie("csrftoken");
    if (!csrfToken) throw new Error("Не удалось получить CSRF-токен.");

    const response = await fetch("/api/v1/accounts/" + accountId + "/preferences/", {
      method: "PATCH",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken,
      },
      body: JSON.stringify({ active_symbols: symbols }),
    });
    if (!response.ok) {
      throw new Error(await describeFailedResponse(response, "сохранение списка активных символов"));
    }
  }

  async function loadActiveQuotes(accountId: string, symbols: string[]): Promise<void> {
    if (symbols.length === 0) {
      quotes = [];
      quoteDirectionsBySymbol = {};
      return;
    }
    const query = new URLSearchParams({ symbols: symbols.join(",") });
    const response = await fetch("/api/v1/accounts/" + accountId + "/quotes/?" + query, { credentials: "same-origin" });
    if (!response.ok) throw new Error(await describeFailedResponse(response, "котировки активных инструментов"));
    const payload = await response.json() as ListPayload<Quote>;
    quotes = payload.results;
    quoteDirectionsBySymbol = {};
    quoteUpdatedAt = payload.updated_at;
  }

  function getQuoteDirection(previousValue: string | undefined, currentValue: string): QuoteDirection {
    if (previousValue === undefined) return "";
    const previous = Number(previousValue);
    const current = Number(currentValue);
    if (!Number.isFinite(previous) || !Number.isFinite(current) || previous === current) return "";
    return current > previous ? "up" : "down";
  }

  function getDailyChangeDirection(value: string | null | undefined): QuoteDirection {
    if (value === undefined || value === null || value.trim() === "") return "";
    const change = Number(value);
    if (!Number.isFinite(change) || change === 0) return "";
    return change > 0 ? "up" : "down";
  }

  async function toggleActiveSymbol(symbol: string): Promise<boolean> {
    if (!selectedAccountId || marketPreferencesSaving) return false;
    const accountId = selectedAccountId;
    const current = activeSymbolsByAccount[accountId] ?? [];
    const next = current.includes(symbol)
      ? current.filter((item) => item !== symbol)
      : [...current, symbol];
    if (next.length > 100) return false;

    marketPreferencesSaving = true;
    try {
      try {
        await saveActiveSymbols(accountId, next);
      } catch (error) {
        marketError = error instanceof Error
          ? error.message
          : "Не удалось сохранить список активных символов на сервере.";
        return false;
      }

      try {
        await loadActiveQuotes(accountId, next);
      } catch (error) {
        marketError = error instanceof Error
          ? error.message
          : "Не удалось обновить котировки активных инструментов.";
      }
      activeSymbolsByAccount = { ...activeSymbolsByAccount, [accountId]: next };
      persistTerminalPreferences();
      if (current.includes(symbol)) {
        chartTabs = chartTabs.filter((tab) => next.includes(tab.symbol));
      }
      if (!next.includes(selectedSymbol)) {
        const remainingTab = chartTabs.find((tab) => next.includes(tab.symbol));
        if (remainingTab) {
          selectChartTab(remainingTab.id);
        } else if (next.length > 0) {
          openChartForSymbol(next[0]);
        } else {
          chartTabs = [];
          activeChartId = "";
          selectedSymbol = "";
          bars = [];
          barsContext = null;
          barsSource = "";
          latestLiveQuote = null;
        }
        persistTerminalPreferences();
      }
      return true;
    } finally {
      marketPreferencesSaving = false;
    }
  }
  function toggleSymbolGroup(path: string): void {
    collapsedSymbolGroups = { ...collapsedSymbolGroups, [path]: !collapsedSymbolGroups[path] };
  }

  async function selectSearchInstrument(symbol: string): Promise<void> {
    if (!activeSymbols.includes(symbol)) {
      const saved = await toggleActiveSymbol(symbol);
      if (!saved) return;
    }
    openChartForSymbol(symbol);
    symbolSearchOpen = false;
    symbolSearch = "";
  }
  async function loadPositions(accountId: string, signal?: AbortSignal): Promise<void> {
    const version = ++positionsRequestVersion;
    try {
      const response = await fetch(`/api/v1/accounts/${accountId}/positions/`, {
        credentials: "same-origin", signal,
      });
      if (!response.ok) throw new Error(await describeFailedResponse(response, "позиции"));
      const payload = await response.json() as ListPayload<Position>;
      if (!Array.isArray(payload.results)) throw new Error("Некорректный ответ списка позиций.");
      if (selectedAccountId !== accountId || version !== positionsRequestVersion) return;
      positions = payload.results;
      positionsUpdatedAt = new Date().toISOString();
      positionsError = "";
    } catch (error) {
      if (selectedAccountId !== accountId || version !== positionsRequestVersion) return;
      positionsError = error instanceof Error ? error.message : "Ошибка загрузки позиций.";
    }
  }

  async function loadAccountData(accountId: string): Promise<void> {
    if (!accountId) return;
    if (selectedAccountId !== accountId) {
      positions = [];
      positionsError = "";
      positionsUpdatedAt = "";
      journalRequestVersion += 1;
      journalEvents = [];
      journalNext = null;
      journalError = "";
    }
    selectedAccountId = accountId;
    const initialMarketSymbol = selectedSymbol;
    const initialMarketTimeframe = timeframe;
    void loadMarketBars(accountId);
    monitorLoading = true;
    accountError = "";
    marketError = "";
    const positionsRequest = loadPositions(accountId);

    try {
      const endpoints = [
        { path: "instruments", label: "инструменты" },
        { path: "orders", label: "ордера" },
        { path: "deals", label: "история сделок" },
      ] as const;
      const [responses, riskResponse] = await Promise.all([
        Promise.all(
          endpoints.map(({ path }) =>
            fetch(`/api/v1/accounts/${accountId}/${path}/`, {
              credentials: "same-origin",
            }),
          ),
        ),
        fetch(`/api/v1/accounts/${accountId}/risk/`, {
          credentials: "same-origin",
        }),
      ]);

      const failedResponses = [
        ...responses.map((response, index) => ({
          response,
          label: endpoints[index].label,
        })),
        { response: riskResponse, label: "профиль риска" },
      ].filter(({ response }) => !response.ok);

      if (failedResponses.length > 0) {
        const failures = await Promise.all(
          failedResponses.map(({ response, label }) =>
            describeFailedResponse(response, label),
          ),
        );
        throw new Error(`Не удалось загрузить данные счёта: ${failures.join("; ")}.`);
      }

      const [instrumentPayload, orderPayload, dealPayload] = await Promise.all(
        responses.map((response) => response.json()),
      ) as [
        ListPayload<Instrument>,
        ListPayload<Order>,
        ListPayload<Deal>,
      ];
      const riskPayload = await riskResponse.json() as RiskProfile;

      instruments = instrumentPayload.results;
      orders = orderPayload.results;
      deals = dealPayload.results;
      riskProfile = riskPayload;
      const preferencesResponse = await fetch(
        `/api/v1/accounts/${accountId}/preferences/`,
        { credentials: "same-origin" },
      );
      if (!preferencesResponse.ok) {
        throw new Error(await describeFailedResponse(preferencesResponse, "настройки Market Watch"));
      }
      const preferencesPayload = await preferencesResponse.json() as AccountTerminalPreferencesPayload;
      const availableSymbols = new Set(instruments.map((instrument) => instrument.symbol));
      const serverActiveSymbols = preferencesPayload.active_symbols;
      const hasServerPreferences = serverActiveSymbols !== null;
      const nextActiveSymbols = serverActiveSymbols !== null
        ? serverActiveSymbols.filter((symbol) => availableSymbols.has(symbol)).slice(0, 100)
        : resolveActiveSymbols(accountId, instruments);
      if (
        !hasServerPreferences
        || JSON.stringify(nextActiveSymbols) !== JSON.stringify(serverActiveSymbols)
      ) {
        await saveActiveSymbols(accountId, nextActiveSymbols);
      }
      activeSymbolsByAccount = { ...activeSymbolsByAccount, [accountId]: nextActiveSymbols };
      persistTerminalPreferences();
      if (!activeSymbols.includes(selectedSymbol)) {
        selectedSymbol = activeSymbols[0] ?? "";
      }
      ensureChartTabs();
      gatewayStatus = "online";
      if (
        selectedSymbol !== initialMarketSymbol
        || timeframe !== initialMarketTimeframe
      ) {
        void loadMarketBars(accountId);
      }
      await loadActiveQuotes(accountId, nextActiveSymbols);
      if (activePanel === "journal") {
        void loadJournal(accountId);
      }
    } catch (error) {
      quotes = [];
      instruments = [];
      orders = [];
      deals = [];
      bars = [];
      barsContext = null;
      riskProfile = null;
      quoteUpdatedAt = "";
      barsSource = "";
      barsUpdatedAt = "";
      gatewayStatus = "error";
      accountError = error instanceof Error
        ? error.message
        : "Ошибка загрузки данных счёта.";
      gatewayStatus = "error";
    } finally {
      await positionsRequest;
      monitorLoading = false;
    }
  }

  let terminalSyncError = $state("");

  let lastDealsSync = 0;
  let lastDealsAccountId = "";

  async function syncTerminalState(accountId: string, isCurrent: () => boolean): Promise<void> {
    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 15000);
    const options = { credentials: "same-origin" as const, signal: controller.signal };
    const refreshDeals = lastDealsAccountId !== accountId || Date.now() - lastDealsSync >= 60000;
    try {
      const paths = refreshDeals ? ["orders", "risk", "deals"] : ["orders", "risk"];
      const responses = await Promise.all([
        ...paths.map((path) => fetch(`/api/v1/accounts/${accountId}/${path}/`, options)),
        fetch("/api/v1/accounts/", options),
      ]);
      if (responses.some((response) => !response.ok)) {
        throw new Error("Не удалось синхронизировать состояние терминала.");
      }
      const payloads = await Promise.all(responses.map((response) => response.json()));
      if (!isCurrent() || selectedAccountId !== accountId) return;
      const [orderPayload, riskPayload] = payloads as [ListPayload<Order>, RiskProfile];
      const accountPayload = payloads[payloads.length - 1] as Account[];
      const dealPayload = refreshDeals ? payloads[2] as ListPayload<Deal> : null;
      if (!Array.isArray(orderPayload.results) || !Array.isArray(accountPayload)
        || (dealPayload && !Array.isArray(dealPayload.results))) {
        throw new Error("Некорректный ответ при синхронизации терминала.");
      }
      orders = orderPayload.results;
      riskProfile = riskPayload;
      accounts = accountPayload;
      if (dealPayload) {
        deals = dealPayload.results;
        lastDealsSync = Date.now();
        lastDealsAccountId = accountId;
      }
      await loadPositions(accountId, controller.signal);
      if (isCurrent() && selectedAccountId === accountId && activePanel === "journal") {
        await loadJournal(accountId, false, true, controller.signal);
      }
    } finally {
      window.clearTimeout(timeout);
      controller.abort();
    }
  }

  async function fetchCsrfToken(): Promise<string> {
    await fetch("/api/v1/csrf/", { credentials: "same-origin" });
    const token = readCookie("csrftoken");
    if (!token) throw new Error("Не удалось получить CSRF-токен. Обновите страницу.");
    return token;
  }

  const AUTH_FIELD_LABELS: Record<string, string> = {
    username: "Имя пользователя",
    password: "Пароль",
  };

  async function describeAuthFailure(response: Response): Promise<string> {
    const payload = await response.clone().json().catch(() => null);
    if (payload && typeof payload === "object") {
      const record = payload as Record<string, unknown>;
      if (typeof record.detail === "string") {
        if (record.detail === "Invalid credentials.") {
          return "Неверное имя пользователя или пароль.";
        }
        if (record.detail.includes("throttled")) {
          return "Слишком много попыток. Подождите немного и повторите.";
        }
        return record.detail;
      }
      const parts: string[] = [];
      for (const [field, messages] of Object.entries(record)) {
        if (Array.isArray(messages)) {
          parts.push(`${AUTH_FIELD_LABELS[field] ?? field}: ${messages.join(" ")}`);
        }
      }
      if (parts.length > 0) return parts.join("; ");
    }
    return `Ошибка аутентификации: HTTP ${response.status}`;
  }

  function toggleAuthMode(): void {
    authMode = authMode === "login" ? "register" : "login";
    authError = "";
    authMessage = "";
    authPassword = "";
    authPasswordConfirm = "";
  }

  async function submitAuth(): Promise<void> {
    authError = "";
    authMessage = "";
    const username = authUsername.trim();
    if (!username || !authPassword) {
      authError = "Заполните имя пользователя и пароль.";
      return;
    }
    if (authMode === "register" && authPassword !== authPasswordConfirm) {
      authError = "Введённые пароли не совпадают.";
      return;
    }

    authSubmitting = true;
    try {
      const csrfToken = await fetchCsrfToken();
      if (authMode === "register") {
        const registerResponse = await fetch("/api/v1/auth/register/", {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          body: JSON.stringify({ username, password: authPassword }),
        });
        if (!registerResponse.ok) {
          authError = await describeAuthFailure(registerResponse);
          return;
        }
      }

      const loginResponse = await fetch("/api/v1/auth/login/", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ username, password: authPassword }),
      });
      if (!loginResponse.ok) {
        if (authMode === "register") {
          // Учётная запись создана; просим войти заново, а не теряем пользователя.
          authMode = "login";
          authMessage = "Учётная запись создана. Войдите с новыми данными.";
        }
        authPassword = "";
        authPasswordConfirm = "";
        authError = await describeAuthFailure(loginResponse);
        return;
      }

      currentUser = (await loginResponse.json()) as CurrentUser;
      authState = "authenticated";
      restoreAdvisorTabPreferences();
      authUsername = "";
      authPassword = "";
      authPasswordConfirm = "";
      authMessage = "";
      await loadUserPreferences();
      await loadAdvisorLibrary();
      await loadAccounts();
    } catch (error) {
      authError = error instanceof Error ? error.message : "Ошибка аутентификации.";
    } finally {
      authSubmitting = false;
    }
  }

  async function restoreSession(): Promise<boolean> {
    try {
      const response = await fetch("/api/v1/auth/me/", { credentials: "same-origin" });
      if (response.ok) {
        currentUser = (await response.json()) as CurrentUser;
        authState = "authenticated";
        return true;
      }
    } catch {
      // Сеть недоступна: показываем экран входа, ошибки повторим при входе.
    }
    currentUser = null;
    authState = "anonymous";
    return false;
  }

  async function loadAdvisorInstances(): Promise<void> {
    const response = await fetch("/api/v1/advisor-instances/", {
      credentials: "same-origin",
    });
    if (response.status === 401 || response.status === 403) {
      expireSession();
      return;
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const payload = await response.json() as { results?: AdvisorInstanceItem[] };
    if (!Array.isArray(payload.results)) {
      throw new Error("Некорректный ответ каталога экземпляров.");
    }
    advisorInstances = payload.results;
    const availableIds = new Set(advisorInstances.map((instance) => instance.id));
    let assignmentsChanged = false;
    chartTabs = chartTabs.map((tab) => {
      if (tab.advisorInstanceId && !availableIds.has(tab.advisorInstanceId)) {
        assignmentsChanged = true;
        return { ...tab, advisorInstanceId: null, autoEnabled: false };
      }
      return tab;
    });
    if (assignmentsChanged) persistTerminalPreferences();
  }

  async function loadAdvisorRuns(): Promise<void> {
    try {
      const response = await fetch("/api/v1/advisor-runs/?page_size=100", {
        credentials: "same-origin",
      });
      if (response.status === 401 || response.status === 403) {
        expireSession();
        return;
      }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const payload = await response.json() as { results?: AdvisorRunItem[] };
      if (!Array.isArray(payload.results)) {
        throw new Error("Некорректный ответ списка запусков советников.");
      }
      advisorRuns = payload.results;
      let changed = false;
      chartTabs = chartTabs.map((tab) => {
        const instrument = instruments.find((item) => item.symbol === tab.symbol);
        const running = advisorRuns.some((run) => (
          run.advisor_instance_id === tab.advisorInstanceId
          && run.account_id === selectedAccountId
          && run.instrument_id === instrument?.id
          && run.timeframe === tab.timeframe
          && ["queued", "starting", "running", "stopping"].includes(run.status)
        ));
        if (tab.autoEnabled !== running) changed = true;
        return tab.autoEnabled === running ? tab : { ...tab, autoEnabled: running };
      });
      if (changed) persistAdvisorTabPreferences();
      advisorRunError = "";
    } catch (error) {
      advisorRunError = error instanceof Error
        ? error.message
        : "Не удалось обновить состояние советников.";
    }
  }

  async function loadAdvisorLogs(
    append = false,
    silent = false,
  ): Promise<void> {
    if (
      (append && (!advisorLogNext || advisorLogLoadingMore))
      || (silent && (advisorLogLoading || advisorLogLoadingMore))
    ) return;

    const requestVersion = ++advisorLogRequestVersion;
    if (append) {
      advisorLogLoadingMore = true;
    } else if (!silent) {
      advisorLogLoading = true;
      advisorLogLoadingMore = false;
      advisorLogError = "";
      advisorLogs = [];
      advisorLogNext = null;
    }

    try {
      let requestUrl: string;
      if (append && advisorLogNext) {
        requestUrl = advisorLogNext;
      } else {
        const url = new URL("/api/v1/advisor-logs/", window.location.origin);
        url.searchParams.set("page_size", "50");
        if (advisorLogLevelFilter) {
          url.searchParams.set("level", advisorLogLevelFilter);
        }
        if (advisorLogInstanceFilter) {
          url.searchParams.set("advisor_instance_id", advisorLogInstanceFilter);
        }
        requestUrl = url.toString();
      }

      const response = await fetch(requestUrl, { credentials: "same-origin" });
      if (response.status === 401 || response.status === 403) {
        expireSession();
        return;
      }
      if (!response.ok) {
        throw new Error(await describeFailedResponse(response, "журнал советников"));
      }
      const payload = await response.json() as {
        next?: string | null;
        results?: AdvisorLogItem[];
      };
      if (requestVersion !== advisorLogRequestVersion) return;
      if (!Array.isArray(payload.results)) {
        throw new Error("Некорректный ответ журнала советников.");
      }

      if (silent) {
        const freshIds = new Set(payload.results.map((item) => item.id));
        advisorLogs = [
          ...payload.results,
          ...advisorLogs.filter((item) => !freshIds.has(item.id)),
        ].slice(0, 300);
      } else if (append) {
        const existingIds = new Set(advisorLogs.map((item) => item.id));
        advisorLogs = [
          ...advisorLogs,
          ...payload.results.filter((item) => !existingIds.has(item.id)),
        ];
        advisorLogNext = payload.next ?? null;
      } else {
        advisorLogs = payload.results;
        advisorLogNext = payload.next ?? null;
      }
      advisorLogError = "";
    } catch (error) {
      if (requestVersion !== advisorLogRequestVersion) return;
      advisorLogError = error instanceof Error
        ? error.message
        : "Не удалось обновить журнал советников.";
    } finally {
      if (requestVersion === advisorLogRequestVersion) {
        advisorLogLoading = false;
        advisorLogLoadingMore = false;
      }
    }
  }

  async function loadAdvisorLibrary(): Promise<void> {
    advisorLibraryLoading = true;
    advisorLibraryError = "";
    try {
      const response = await fetch("/api/v1/advisors/library/", {
        credentials: "same-origin",
      });
      if (response.status === 401 || response.status === 403) {
        expireSession();
        return;
      }
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const payload = await response.json() as { results?: AdvisorLibraryItem[] };
      if (!Array.isArray(payload.results)) {
        throw new Error("Некорректный ответ библиотеки советников.");
      }
      advisorScripts = payload.results;
      await loadAdvisorInstances();
    } catch (error) {
      advisorLibraryError = error instanceof Error
        ? error.message
        : "Не удалось загрузить библиотеку советников.";
    } finally {
      advisorLibraryLoading = false;
    }
  }

  function navigateToPage(page: AppPage): void {
    activePage = page;
    const url = new URL(window.location.href);
    if (page === "terminal") {
      url.searchParams.delete("page");
    } else {
      url.searchParams.set("page", page);
    }
    window.history.pushState({ page }, "", url);
    if (page === "advisors") void loadAdvisorLibrary();
  }

  function syncPageFromHistory(): void {
    const requestedPage = new URLSearchParams(window.location.search).get("page");
    activePage = requestedPage === "profile" || requestedPage === "advisors"
      ? requestedPage
      : "terminal";
    if (activePage === "advisors") void loadAdvisorLibrary();
  }

  function openAdvisorAddDialog(): void {
    advisorLibraryError = "";
    advisorAddOpen = true;
  }

  function openAdvisorInstanceDialog(
    advisor: AdvisorLibraryItem,
    instance?: AdvisorInstanceItem,
    assignToChartId = "",
  ): void {
    advisorInstanceError = "";
    advisorInstanceTargetChartId = assignToChartId;
    advisorInstanceEditId = instance?.id ?? "";
    advisorInstanceScriptId = advisor.id;
    advisorInstanceName = instance?.name ?? advisor.name;
    advisorInstanceParameters = instance
      ? { ...instance.parameters }
      : Object.fromEntries(
          Object.entries(advisor.parameter_schema).map(([key, definition]) => [
            key,
            definition.default,
          ]),
        ) as Record<string, string | number | boolean>;
    advisorInstanceDialogOpen = true;
  }

  function updateAdvisorInstanceParameter(name: string, event: Event): void {
    const input = event.currentTarget as HTMLInputElement | HTMLSelectElement;
    const definition = selectedAdvisorInstanceScript?.parameter_schema[name];
    if (!definition) return;

    let value: string | number | boolean = input.value;
    if (definition.type === "boolean" && input instanceof HTMLInputElement) {
      value = input.checked;
    } else if (definition.type === "integer" || definition.type === "number") {
      const parsed = Number(input.value);
      if (input.value.trim() === "" || !Number.isFinite(parsed)) return;
      if (definition.type === "integer" && !Number.isInteger(parsed)) return;
      value = parsed;
    }
    advisorInstanceParameters = {
      ...advisorInstanceParameters,
      [name]: value,
    };
  }

  async function saveAdvisorInstance(): Promise<void> {
    if (!advisorInstanceScriptId || advisorInstanceSaving) return;
    advisorInstanceSaving = true;
    advisorInstanceError = "";
    try {
      const csrfToken = await fetchCsrfToken();
      const isEditing = advisorInstanceEditId !== "";
      const response = await fetch(
        isEditing
          ? `/api/v1/advisor-instances/${advisorInstanceEditId}/`
          : "/api/v1/advisor-instances/",
        {
          method: isEditing ? "PATCH" : "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          body: JSON.stringify({
            ...(isEditing ? {} : { advisor_script_id: advisorInstanceScriptId }),
            name: advisorInstanceName,
            parameters: advisorInstanceParameters,
          }),
        },
      );
      const payload = await response.json().catch(() => null) as
        | AdvisorInstanceItem
        | Record<string, unknown>
        | null;
      if (response.status === 401 || response.status === 403) {
        expireSession();
        return;
      }
      if (!response.ok) {
        const errors = payload && typeof payload === "object"
          ? Object.values(payload).flatMap((value) => Array.isArray(value) ? value : [value])
            .filter((value) => typeof value === "string").join(" ")
          : "";
        throw new Error(errors || `Не удалось сохранить экземпляр: HTTP ${response.status}`);
      }
      const instance = payload as AdvisorInstanceItem;
      advisorInstances = [
        instance,
        ...advisorInstances.filter((item) => item.id !== instance.id),
      ];
      if (!isEditing && advisorInstanceTargetChartId) {
        chartTabs = chartTabs.map((tab) => tab.id === advisorInstanceTargetChartId
          ? { ...tab, advisorInstanceId: instance.id, autoEnabled: false }
          : tab);
        persistTerminalPreferences();
      }
      advisorInstanceTargetChartId = "";
      advisorInstanceDialogOpen = false;
      advisorInstanceError = "";
    } catch (error) {
      advisorInstanceError = error instanceof Error
        ? error.message
        : "Не удалось сохранить экземпляр советника.";
    } finally {
      advisorInstanceSaving = false;
    }
  }

  async function deleteAdvisorInstance(instance: AdvisorInstanceItem): Promise<void> {
    if (!window.confirm(`Удалить экземпляр «${instance.name}»?`)) return;
    advisorInstanceError = "";
    try {
      const csrfToken = await fetchCsrfToken();
      const response = await fetch(
        `/api/v1/advisor-instances/${instance.id}/`,
        {
          method: "DELETE",
          credentials: "same-origin",
          headers: { "X-CSRFToken": csrfToken },
        },
      );
      if (response.status === 401 || response.status === 403) {
        expireSession();
        return;
      }
      if (!response.ok) throw new Error(`Не удалось удалить экземпляр: HTTP ${response.status}`);
      advisorInstances = advisorInstances.filter((item) => item.id !== instance.id);
      chartTabs = chartTabs.map((tab) => tab.advisorInstanceId === instance.id
        ? { ...tab, advisorInstanceId: null, autoEnabled: false }
        : tab);
      persistTerminalPreferences();
    } catch (error) {
      advisorInstanceError = error instanceof Error
        ? error.message
        : "Не удалось удалить экземпляр советника.";
    }
  }

  async function openAdvisorScriptPickerForChart(): Promise<void> {
    if (!activeChartId) return;
    advisorInstanceTargetChartId = activeChartId;
    advisorLibraryError = "";
    advisorScriptPickerOpen = true;
    await loadAdvisorLibrary();
  }

  function createAdvisorInstanceFromChart(advisor: AdvisorLibraryItem): void {
    const chartId = advisorInstanceTargetChartId || activeChartId;
    advisorScriptPickerOpen = false;
    openAdvisorInstanceDialog(advisor, undefined, chartId);
  }

  function closeAdvisorInstanceDialog(): void {
    if (advisorInstanceSaving) return;
    advisorInstanceDialogOpen = false;
    advisorInstanceTargetChartId = "";
  }

  async function openAdvisorAssignment(): Promise<void> {
    advisorLibraryError = "";
    advisorSelectedId = activeChartTab?.advisorInstanceId ?? "";
    advisorAssignmentOpen = true;
    await Promise.all([loadAdvisorLibrary(), loadAdvisorRuns()]);
    advisorSelectedId = activeChartTab?.advisorInstanceId ?? "";
  }

  function assignAdvisorToActiveChart(advisorInstanceId: string): void {
    if (!activeChartId) return;
    if (
      advisorInstanceId
      && !advisorInstances.some((instance) => instance.id === advisorInstanceId)
    ) {
      advisorLibraryError = "Выбранный экземпляр отсутствует в каталоге.";
      return;
    }
    chartTabs = chartTabs.map((tab) => tab.id === activeChartId
      ? { ...tab, advisorInstanceId: advisorInstanceId || null, autoEnabled: false }
      : tab);
    persistTerminalPreferences();
    advisorAssignmentOpen = false;
    advisorLibraryError = "";
  }

  async function toggleActiveAdvisorAuto(): Promise<void> {
    if (
      advisorRunBusy
      || !activeChartTab?.advisorInstanceId
      || !activeAccount
      || !selectedInstrument
    ) return;

    const isDemoGateway = (
      activeAccount.environment === "demo"
      && activeAccount.broker.adapter_key === "demo-gateway"
    );
    const isMt5Account = (
      activeAccount.broker.adapter_key === "mt5"
      && (activeAccount.environment === "demo" || activeAccount.environment === "real")
    );
    if (!isDemoGateway && !isMt5Account) {
      advisorRunError = "Советники поддерживают Demo Gateway и MT5.";
      return;
    }

    const requiresLiveConfirmation = (
      isMt5Account && activeAccount.environment === "real"
    );
    const willStart = activeAdvisorRun === null;
    if (willStart && requiresLiveConfirmation) {
      if (!riskProfile?.trading_enabled || riskProfile.is_halted) {
        advisorRunError = riskProfile?.is_halted
          ? "Торговля остановлена Risk Manager. Сначала устраните блокировку."
          : "Сначала разрешите торговлю для этого счёта в настройках Risk.";
        return;
      }
      const confirmed = window.confirm(
        `Вы разрешаете советнику отправлять реальные торговые заявки через MT5 на счёте «${activeAccount.name}» по инструменту ${selectedInstrument.symbol}. Все заявки пройдут Risk Manager. Продолжить?`,
      );
      if (!confirmed) return;
    }

    const liveConfirmation = requiresLiveConfirmation
      ? { confirm_live_trading: true }
      : undefined;

    advisorRunBusy = true;
    advisorRunError = "";
    try {
      const csrfToken = await fetchCsrfToken();
      const sendAction = async (url: string, payload?: Record<string, unknown>) => {
        const response = await fetch(url, {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          ...(payload ? { body: JSON.stringify(payload) } : {}),
        });
        const result = await response.json().catch(() => null) as
          | Record<string, unknown>
          | null;
        if (response.status === 401 || response.status === 403) {
          expireSession();
          throw new Error("Сессия завершена. Войдите снова.");
        }
        if (!response.ok) {
          throw new Error(
            typeof result?.detail === "string"
              ? result.detail
              : `Запрос к Strategy Runner завершился с HTTP ${response.status}.`,
          );
        }
        return result;
      };

      const actionUrl = (runId: string, action: "start" | "stop" | "restart") =>
        `/api/v1/advisor-runs/${runId}/${action}/`;

      if (activeAdvisorRun) {
        if (activeAdvisorRun.status === "stopping") {
          throw new Error("Советник уже останавливается. Дождитесь подтверждения Runner.");
        }
        await sendAction(actionUrl(activeAdvisorRun.id, "stop"));
      } else if (matchingAdvisorRun) {
        const action = matchingAdvisorRun.status === "failed" ? "restart" : "start";
        await sendAction(actionUrl(matchingAdvisorRun.id, action), liveConfirmation);
      } else {
        const created = await sendAction("/api/v1/advisor-runs/", {
          advisor_instance_id: activeChartTab.advisorInstanceId,
          account_id: selectedAccountId,
          instrument_id: selectedInstrument.id,
          timeframe,
        });
        const runId = typeof created?.id === "string" ? created.id : "";
        if (!runId) throw new Error("Backend не вернул идентификатор запуска.");
        await sendAction(actionUrl(runId, "start"), liveConfirmation);
      }
      await loadAdvisorRuns();
    } catch (error) {
      advisorRunError = error instanceof Error
        ? error.message
        : "Не удалось изменить состояние советника.";
    } finally {
      advisorRunBusy = false;
    }
  }

  async function uploadAdvisorSource(event: Event): Promise<void> {
    const input = event.currentTarget as HTMLInputElement;
    const file = input.files?.[0];
    if (!file) return;

    advisorLibraryError = "";
    if (!file.name.toLowerCase().endsWith(".adv")) {
      advisorLibraryError = "Допускаются файлы советников с расширением .adv.";
      input.value = "";
      return;
    }
    if (file.size > 256 * 1024) {
      advisorLibraryError = "Размер кода не должен превышать 256 КиБ.";
      input.value = "";
      return;
    }

    advisorLibrarySaving = true;
    try {
      let code: string;
      try {
        code = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      } catch {
        throw new Error("Файл должен содержать текст в кодировке UTF-8.");
      }
      if (new TextEncoder().encode(code).length > 256 * 1024) {
        throw new Error("Размер кода не должен превышать 256 КиБ.");
      }

      const csrfToken = await fetchCsrfToken();
      const response = await fetch("/api/v1/advisors/library/", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ code }),
      });
      const payload = await response.json().catch(() => null) as
        | AdvisorLibraryItem
        | Record<string, unknown>
        | null;
      if (response.status === 401 || response.status === 403) {
        expireSession();
        return;
      }
      if (!response.ok) {
        const errors = payload && typeof payload === "object"
          ? Object.values(payload).flatMap((value) => Array.isArray(value) ? value : [value])
            .filter((value) => typeof value === "string").join(" ")
          : "";
        throw new Error(errors || `Не удалось сохранить советник: HTTP ${response.status}`);
      }
      const advisor = payload as AdvisorLibraryItem;
      advisorScripts = [
        advisor,
        ...advisorScripts.filter((item) => item.id !== advisor.id),
      ];
      advisorAddOpen = false;
      advisorLibraryError = "";
    } catch (error) {
      advisorLibraryError = error instanceof Error
        ? error.message
        : "Не удалось загрузить код советника.";
    } finally {
      advisorLibrarySaving = false;
      input.value = "";
    }
  }

  async function deleteAdvisor(advisor: AdvisorLibraryItem): Promise<void> {
    if (deletingAdvisorId) return;
    if (!window.confirm(`Удалить советник «${advisor.name}» версии ${advisor.version}?`)) {
      return;
    }

    deletingAdvisorId = advisor.id;
    advisorLibraryError = "";
    try {
      const csrfToken = await fetchCsrfToken();
      const response = await fetch(`/api/v1/advisors/library/${advisor.id}/`, {
        method: "DELETE",
        credentials: "same-origin",
        headers: { "X-CSRFToken": csrfToken },
      });
      if (response.status === 401 || response.status === 403) {
        expireSession();
        return;
      }
      if (!response.ok) {
        const payload = await response.json().catch(() => null) as { detail?: string } | null;
        throw new Error(payload?.detail || `Не удалось удалить советник: HTTP ${response.status}`);
      }

      advisorScripts = advisorScripts.filter((item) => item.id !== advisor.id);
    } catch (error) {
      advisorLibraryError = error instanceof Error
        ? error.message
        : "Не удалось удалить советник.";
    } finally {
      deletingAdvisorId = "";
    }
  }

  async function loadUserPreferences(): Promise<void> {
    settingsLoading = true;
    settingsError = "";
    settingsMessage = "";

    try {
      const response = await fetch("/api/v1/auth/preferences/", {
        credentials: "same-origin",
      });
      if (response.status === 401) {
        expireSession();
        return;
      }
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      userPreferences = (await response.json()) as UserPreferences;
      showMarketWatch = userPreferences.show_market_watch;
      if (chartTabs.length === 0) {
        timeframe = userPreferences.default_timeframe;
        chartType = userPreferences.default_chart_type;
      }
    } catch {
      settingsError = "Не удалось загрузить настройки. Повторите попытку.";
    } finally {
      settingsLoading = false;
    }
  }

  async function toggleMarketWatchVisibility(): Promise<void> {
    if (marketWatchVisibilitySaving) return;

    const previousVisibility = showMarketWatch;
    const nextVisibility = !previousVisibility;
    marketWatchVisibilitySaving = true;
    showMarketWatch = nextVisibility;
    userPreferences = { ...userPreferences, show_market_watch: nextVisibility };
    persistTerminalPreferences();

    try {
      const csrfToken = await fetchCsrfToken();
      const response = await fetch("/api/v1/auth/preferences/", {
        method: "PATCH",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({ show_market_watch: nextVisibility }),
      });
      if (response.status === 401) {
        expireSession();
        return;
      }
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      userPreferences = (await response.json()) as UserPreferences;
      showMarketWatch = userPreferences.show_market_watch;
      persistTerminalPreferences();
      terminalSyncError = "";
    } catch {
      showMarketWatch = previousVisibility;
      userPreferences = {
        ...userPreferences,
        show_market_watch: previousVisibility,
      };
      persistTerminalPreferences();
      terminalSyncError = "Не удалось сохранить видимость Market Watch.";
    } finally {
      marketWatchVisibilitySaving = false;
    }
  }

  async function saveUserPreferences(): Promise<void> {
    settingsSaving = true;
    settingsError = "";
    settingsMessage = "";

    try {
      const csrfToken = await fetchCsrfToken();
      const response = await fetch("/api/v1/auth/preferences/", {
        method: "PATCH",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify(userPreferences),
      });
      if (response.status === 401) {
        expireSession();
        return;
      }
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }

      userPreferences = (await response.json()) as UserPreferences;
      showMarketWatch = userPreferences.show_market_watch;
      if (chartTabs.length === 0) {
        timeframe = userPreferences.default_timeframe;
        chartType = userPreferences.default_chart_type;
      }
      persistTerminalPreferences();
      settingsMessage = "Настройки сохранены.";
    } catch {
      settingsError = "Не удалось сохранить настройки. Проверьте соединение и повторите попытку.";
    } finally {
      settingsSaving = false;
    }
  }

  async function logout(): Promise<void> {
    logoutError = "";
    try {
      const csrfToken = await fetchCsrfToken();
      const response = await fetch("/api/v1/auth/logout/", {
        method: "POST",
        credentials: "same-origin",
        headers: { "X-CSRFToken": csrfToken },
      });
      if (!response.ok) {
        // Сессия на сервере ещё может быть действующей; не сбрасываем
        // локальное состояние и сообщаем пользователю о повторе.
        logoutError = `Не удалось завершить сессию: HTTP ${response.status}. Повторите попытку.`;
        return;
      }
    } catch {
      logoutError = "Не удалось завершить сессию. Проверьте соединение и повторите попытку.";
      return;
    }
    expireSession();
  }

  function clearAccountData(): void {
    accountStatus = "auth";
    gatewayStatus = "checking";
    accounts = [];
    quotes = [];
    positions = [];
    orders = [];
    deals = [];
    bars = [];
    barsContext = null;
    riskProfile = null;
    journalRequestVersion += 1;
    journalEvents = [];
    journalNext = null;
    selectedAccountId = "";
  }

  function expireSession(): void {
    clearAccountData();
    advisorScripts = [];
    advisorInstances = [];
    advisorAssignmentOpen = false;
    advisorAddOpen = false;
    advisorInstanceDialogOpen = false;
    advisorLibraryError = "";
    currentUser = null;
    userPreferences = {
      default_timeframe: "M5",
      default_chart_type: "candles",
      show_market_watch: true,
    };
    authState = "anonymous";
    authMode = "login";
    authError = "";
    authMessage = "";
    authUsername = "";
    authPassword = "";
    authPasswordConfirm = "";
    logoutError = "";
  }

  async function loadAccounts(): Promise<void> {
    accountStatus = "loading";
    accountError = "";

    try {
      const response = await fetch("/api/v1/accounts/", {
        credentials: "same-origin",
      });

      if (response.status === 401 || response.status === 403) {
        expireSession();
        return;
      }

      if (!response.ok) {
        throw new Error("Не удалось получить список счетов.");
      }

      accounts = await response.json();
      accountStatus = "ready";
      gatewayStatus = accounts.length > 0 ? "online" : "checking";

      if (accounts.length > 0) {
        const selectedAccount = accounts.find((account) => account.id === selectedAccountId);
        await loadAccountData(selectedAccount?.id ?? accounts[0].id);
      } else {
        quotes = [];
        positions = [];
        orders = [];
        deals = [];
        bars = [];
        barsContext = null;
        riskProfile = null;
        selectedAccountId = "";
      }
    } catch (error) {
      accountStatus = "error";
      gatewayStatus = "error";
      accountError = error instanceof Error ? error.message : "Ошибка загрузки счетов.";
    }
  }


  function advisorTabPreferencesKey(): string {
    return currentUser
      ? `mtlink.terminal.advisors.v2.${currentUser.id}`
      : "";
  }

  function persistAdvisorTabPreferences(): void {
    const key = advisorTabPreferencesKey();
    if (!key) return;
    try {
      const preferences = Object.fromEntries(
        chartTabs
          .filter((tab) => tab.advisorInstanceId !== null)
          .map((tab) => [tab.id, {
            advisorInstanceId: tab.advisorInstanceId,
            autoEnabled: tab.autoEnabled,
          }]),
      );
      window.localStorage.setItem(key, JSON.stringify(preferences));
    } catch {
      // Advisor preferences are optional; library and chart features remain available.
    }
  }

  function restoreAdvisorTabPreferences(): void {
    const key = advisorTabPreferencesKey();
    if (!key) return;
    try {
      const raw = window.localStorage.getItem(key);
      if (!raw) return;
      const saved = JSON.parse(raw) as Record<string, unknown>;
      chartTabs = chartTabs.map((tab) => {
        const item = saved[tab.id];
        if (!item || typeof item !== "object") return tab;
        const preference = item as Record<string, unknown>;
        const advisorInstanceId = typeof preference.advisorInstanceId === "string"
          ? preference.advisorInstanceId
          : null;
        return {
          ...tab,
          advisorInstanceId,
          // Server-side AdvisorRun is the source of truth for Auto state.
          autoEnabled: false,
        };
      });
    } catch {
      // Invalid or old per-user advisor preferences are ignored.
    }
  }

  function persistTerminalPreferences(): void {
    try {
      window.localStorage.setItem("mtlink.terminal.preferences.v1", JSON.stringify({
        selectedAccountId,
        chartTabs: chartTabs.map(({ id, symbol, timeframe, chartType, scale }) => ({
          id, symbol, timeframe, chartType, scale,
        })),
        activeChartId,
        activePanel,
        showMarketWatch,
        activeSymbolsByAccount,
      }));
    } catch {
      // Preferences are optional; terminal functionality must remain available.
    }
    persistAdvisorTabPreferences();
  }

  function restoreTerminalPreferences(): void {
    try {
      const raw = window.localStorage.getItem("mtlink.terminal.preferences.v1");
      if (!raw) return;
      const saved = JSON.parse(raw) as Record<string, unknown>;
      if (typeof saved.selectedAccountId === "string") selectedAccountId = saved.selectedAccountId;
      if (typeof saved.activeChartId === "string") activeChartId = saved.activeChartId;
      if (saved.activePanel === "history" || saved.activePanel === "journal" || saved.activePanel === "advisor") {
        activePanel = saved.activePanel;
      } else if (saved.activePanel === "trade") {
        activePanel = "trade";
      }
      if (typeof saved.showMarketWatch === "boolean") showMarketWatch = saved.showMarketWatch;
      if (saved.activeSymbolsByAccount && typeof saved.activeSymbolsByAccount === "object") {
        activeSymbolsByAccount = Object.fromEntries(
          Object.entries(saved.activeSymbolsByAccount as Record<string, unknown>)
            .filter((entry): entry is [string, string[]] => Array.isArray(entry[1]) && entry[1].every((item) => typeof item === "string")),
        );
      }
      if (Array.isArray(saved.chartTabs)) {
        chartTabs = saved.chartTabs.flatMap((item): TerminalChartTab[] => {
          if (!item || typeof item !== "object") return [];
          const tab = item as Record<string, unknown>;
          if (typeof tab.id !== "string" || typeof tab.symbol !== "string" || typeof tab.timeframe !== "string") return [];
          const savedChartType: ChartType = tab.chartType === "line" || tab.chartType === "bars" ? tab.chartType : "candles";
          const savedScale = typeof tab.scale === "number" && Number.isFinite(tab.scale)
            ? Math.min(2.4, Math.max(0.6, tab.scale))
            : 1;
          return [{
            id: tab.id,
            symbol: tab.symbol,
            timeframe: tab.timeframe,
            chartType: savedChartType,
            scale: savedScale,
            advisorInstanceId: null,
            autoEnabled: false,
          }];
        });
      }
      const activeTab = chartTabs.find((tab) => tab.id === activeChartId) ?? chartTabs[0];
      if (activeTab) {
        activeChartId = activeTab.id;
        selectedSymbol = activeTab.symbol;
        timeframe = activeTab.timeframe;
        chartType = activeTab.chartType;
        chartScale = activeTab.scale;
      }
    } catch {
      chartTabs = [];
      activeChartId = "";
    }
  }

  function updateActiveChartTab(): void {
    chartTabs = chartTabs.map((tab) => tab.id === activeChartId
      ? { ...tab, symbol: selectedSymbol, timeframe, chartType, scale: chartScale }
      : tab);
    persistTerminalPreferences();
  }

  function ensureChartTabs(): void {
    const symbols = new Set(activeSymbols);
    chartTabs = chartTabs.filter((tab) => symbols.has(tab.symbol));
    if (!symbols.has(selectedSymbol)) selectedSymbol = activeSymbols[0] ?? "";
    if (chartTabs.length === 0 && selectedSymbol) {
      const tab: TerminalChartTab = {
        id: crypto.randomUUID(),
        symbol: selectedSymbol,
        timeframe,
        chartType,
        scale: chartScale,
        advisorInstanceId: null,
        autoEnabled: false,
      };
      chartTabs = [tab];
      activeChartId = tab.id;
    }
    const activeTab = chartTabs.find((tab) => tab.id === activeChartId) ?? chartTabs[0];
    if (activeTab) {
      activeChartId = activeTab.id;
      selectedSymbol = activeTab.symbol;
      timeframe = activeTab.timeframe;
      chartType = activeTab.chartType;
      chartScale = activeTab.scale;
    }
    persistTerminalPreferences();
  }

  function selectChartTab(tabId: string): void {
    const tab = chartTabs.find((item) => item.id === tabId);
    if (!tab) return;
    activeChartId = tab.id;
    selectedSymbol = tab.symbol;
    timeframe = tab.timeframe;
    chartType = tab.chartType;
    chartScale = tab.scale;
    persistTerminalPreferences();
    void loadMarketBars(selectedAccountId);
  }

  function openChartForSymbol(symbol: string): void {
    const existing = chartTabs.find((tab) => tab.symbol === symbol);
    if (existing) {
      selectChartTab(existing.id);
      return;
    }
    const tab: TerminalChartTab = {
      id: crypto.randomUUID(),
      symbol,
      timeframe: userPreferences.default_timeframe,
      chartType: userPreferences.default_chart_type,
      scale: 1,
      advisorInstanceId: null,
      autoEnabled: false,
    };
    chartTabs = [...chartTabs, tab];
    activeChartId = tab.id;
    selectedSymbol = tab.symbol;
    timeframe = tab.timeframe;
    chartType = tab.chartType;
    chartScale = tab.scale;
    persistTerminalPreferences();
    void loadMarketBars(selectedAccountId);
  }

  function addChartTab(): void {
    const symbol = activeSymbols.find((item) => !chartTabs.some((tab) => tab.symbol === item))
      ?? activeSymbols[0];
    if (symbol) openChartForSymbol(symbol);
  }

  function closeChartTab(tabId: string): void {
    if (chartTabs.length <= 1) return;
    chartTabs = chartTabs.filter((tab) => tab.id !== tabId);
    if (activeChartId === tabId) {
      selectChartTab(chartTabs[0].id);
    } else {
      persistTerminalPreferences();
    }
  }

  function setChartTimeframe(event: Event): void {
    timeframe = (event.currentTarget as HTMLSelectElement).value;
    updateActiveChartTab();
    void loadMarketBars(selectedAccountId);
  }

  function setChartType(value: ChartType): void {
    chartType = value;
    updateActiveChartTab();
  }

  function zoomChart(delta: number): void {
    chartScale = Math.min(2.4, Math.max(0.6, Number((chartScale + delta).toFixed(1))));
    updateActiveChartTab();
  }

  function journalSubsystemLabel(subsystem: JournalEvent["subsystem"]): string {
    const labels: Record<JournalEvent["subsystem"], string> = {
      system: "Система",
      network: "Сеть",
      trade: "Торговля",
      gateway: "Шлюз",
      advisor: "Советник",
    };
    return labels[subsystem] ?? subsystem;
  }

  function journalLevelLabel(level: JournalEvent["level"]): string {
    const labels: Record<JournalEvent["level"], string> = {
      debug: "Отладка",
      info: "Информация",
      warning: "Предупреждение",
      error: "Ошибка",
      critical: "Критическая",
    };
    return labels[level] ?? level;
  }

  async function loadJournal(accountId: string, append = false, silent = false, signal?: AbortSignal): Promise<void> {
    if (!accountId || (append && (!journalNext || journalLoadingMore))
      || (silent && (journalLoading || journalLoadingMore))) return;

    const requestVersion = ++journalRequestVersion;
    if (append) {
      journalLoadingMore = true;
    } else if (!silent) {
      journalLoading = true;
      journalLoadingMore = false;
      journalError = "";
      journalEvents = [];
      journalNext = null;
      journalExpanded = false;
    }

    try {
      let requestUrl: string;
      if (append && journalNext) {
        requestUrl = journalNext;
      } else {
        const url = new URL(
          `/api/v1/accounts/${accountId}/journal/`,
          window.location.origin,
        );
        if (journalLevelFilter) url.searchParams.set("level", journalLevelFilter);
        if (journalSubsystemFilter) url.searchParams.set("subsystem", journalSubsystemFilter);
        if (journalFromDate) {
          url.searchParams.set(
            "from",
            new Date(`${journalFromDate}T00:00:00`).toISOString(),
          );
        }
        if (journalToDate) {
          const end = new Date(`${journalToDate}T00:00:00`);
          end.setDate(end.getDate() + 1);
          url.searchParams.set("to", end.toISOString());
        }
        requestUrl = url.toString();
      }

      const response = await fetch(requestUrl, { credentials: "same-origin", signal });
      if (!response.ok) {
        throw new Error(await describeFailedResponse(response, "журнал событий"));
      }
      const payload = await response.json() as JournalListPayload;
      if (requestVersion !== journalRequestVersion || accountId !== selectedAccountId) return;

      if (silent && journalExpanded) {
        const freshIds = new Set(payload.results.map((event) => event.id));
        journalEvents = [...payload.results, ...journalEvents.filter((event) => !freshIds.has(event.id))];
      } else {
        journalEvents = append
          ? [...journalEvents, ...payload.results.filter((event) => !journalEvents.some((old) => old.id === event.id))]
          : payload.results;
        journalNext = payload.next;
      }
      if (append) journalExpanded = true;
      journalError = "";
    } catch (error) {
      if (requestVersion !== journalRequestVersion || accountId !== selectedAccountId) return;
      journalError = error instanceof Error
        ? error.message
        : "Не удалось загрузить журнал событий.";
    } finally {
      if (requestVersion === journalRequestVersion) {
        journalLoading = false;
        journalLoadingMore = false;
      }
    }
  }

  function setActivePanel(panel: TerminalPanel): void {
    activePanel = panel;
    persistTerminalPreferences();
    if (panel === "journal" && selectedAccountId) {
      void loadJournal(selectedAccountId);
    }
    if (panel === "advisor") {
      void loadAdvisorLogs();
    }
  }

  function handleBrokerChange(event: Event): void {
    const slug = (event.currentTarget as HTMLSelectElement).value;
    const account = accounts.find((item) => item.broker.slug === slug);
    if (account) selectAccount(account.id);
  }

  function selectAccount(accountId: string): void {
    if (!accountId || accountId === selectedAccountId) return;
    newOrderOpen = false;
    tradeMessage = "";
    tradeError = "";
    tradePendingKey = "";
    tradePendingFingerprint = "";
    journalRequestVersion += 1;
    journalEvents = [];
    journalNext = null;
    journalError = "";
    positionsRequestVersion += 1;
    positions = [];
    positionsError = "";
    positionsUpdatedAt = "";
    selectedAccountId = accountId;
    persistTerminalPreferences();
    void loadAccountData(accountId);
  }

  function handleAccountChange(event: Event): void {
    selectAccount((event.currentTarget as HTMLSelectElement).value);
  }

  async function submitTrade(payload: Record<string, string | null>): Promise<void> {
    tradeSubmitting = true;
    tradeError = "";
    tradeMessage = "";

    try {
      const fingerprint = JSON.stringify({
        accountId: selectedAccountId,
        payload,
      });
      if (tradePendingFingerprint !== fingerprint) {
        tradePendingFingerprint = fingerprint;
        tradePendingKey = crypto.randomUUID();
      }

      await fetch("/api/v1/csrf/", { credentials: "same-origin" });
      const csrfToken = readCookie("csrftoken");
      if (!csrfToken) {
        throw new Error("Не удалось получить CSRF-токен. Обновите страницу.");
      }

      const response = await fetch(
        `/api/v1/accounts/${selectedAccountId}/trade-requests/`,
        {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
            "Idempotency-Key": tradePendingKey,
          },
          body: JSON.stringify(payload),
        },
      );
      const result = await response.json();
      tradePendingKey = "";
      tradePendingFingerprint = "";
      if (!response.ok) {
        throw new Error(result.detail ?? "Не удалось отправить торговую команду.");
      }

      const operation = String(payload.operation ?? "");
      if (result.status === "unknown") {
        tradeError = operation === "close_position"
          ? "Брокер не подтвердил закрытие. Позиция оставлена на сверку, новые входы заблокированы. Проверьте History у брокера и не повторяйте команду."
          : "Брокер не подтвердил результат. Обновите позиции и историю сделок; не отправляйте эту команду повторно.";
      } else {
        const account = accounts.find((item) => item.id === selectedAccountId);
        const isDemo = account?.broker.adapter_key === "demo-gateway";
        tradeMessage = result.status === "risk_rejected"
          ? `Отклонено Risk Manager: ${result.risk_message} (${result.risk_code})`
          : operation === "place_pending_order"
            ? "Отложенная заявка создана и ожидает исполнения."
            : operation === "modify_pending_order"
              ? "Параметры отложенной заявки изменены."
              : operation === "cancel_pending_order"
                ? "Отложенная заявка отменена."
                : operation === "modify_position_protection"
                  ? "Защитные уровни позиции обновлены."
                  : operation === "close_position"
                    ? result.status === "partially_filled"
                      ? "Брокер подтвердил частичное закрытие позиции."
                      : "Брокер подтвердил закрытие позиции."
                    : result.status === "filled"
                      ? (isDemo ? "Демо-операция исполнена." : "Торговая операция исполнена брокером.")
                      : result.status === "partially_filled"
                        ? "Часть позиции исполнена."
                        : `Статус команды: ${result.status}`;
      }
      await loadAccountData(selectedAccountId);
    } catch (error) {
      tradeError = error instanceof Error
        ? error.message
        : "Ошибка отправки торговой команды.";
    } finally {
      tradeSubmitting = false;
    }
  }

  function openNewOrder(): void {
    tradeError = "";
    tradeMessage = "";
    tradeStopLoss = "";
    tradeTakeProfit = "";
    newOrderComment = "";
    newOrderPrice = selectedQuote?.ask ?? "";
    tradeVolume = selectedInstrument?.min_volume ?? tradeVolume;
    newOrderType = "market";
    newOrderOpen = true;
  }

  function handleNewOrderTypeChange(event: Event): void {
    newOrderType = (event.currentTarget as HTMLSelectElement).value;
    if (newOrderType === "market") return;

    const tickSize = Number(
      selectedInstrument?.tick_size
      || selectedInstrument?.point
      || 10 ** -(selectedInstrument?.digits ?? 5),
    );
    const digits = selectedInstrument?.digits ?? 5;
    const isBuy = newOrderType.startsWith("buy");
    const isLimit = newOrderType.endsWith("limit");
    const basePrice = Number(isBuy ? selectedQuote?.ask : selectedQuote?.bid);
    if (!Number.isFinite(tickSize) || tickSize <= 0 || !Number.isFinite(basePrice)) return;

    const direction = isBuy === isLimit ? -1 : 1;
    newOrderPrice = (basePrice + direction * tickSize).toFixed(digits);
  }

  function adjustNewOrderPrice(field: "sl" | "tp", direction: -1 | 1): void {
    const tickSize = Number(
      selectedInstrument?.tick_size
      || selectedInstrument?.point
      || 10 ** -(selectedInstrument?.digits ?? 5),
    );
    const isBuy = newOrderType === "market" || newOrderType.startsWith("buy");
    const entryPrice = newOrderType === "market"
      ? Number(isBuy ? selectedQuote?.ask : selectedQuote?.bid)
      : Number(newOrderPrice);
    if (!Number.isFinite(tickSize) || tickSize <= 0 || !Number.isFinite(entryPrice)) return;

    const protectiveOffset = field === "sl"
      ? (isBuy ? -tickSize : tickSize)
      : (isBuy ? tickSize : -tickSize);
    const nearestValidPrice = entryPrice + protectiveOffset;
    const currentValue = Number(field === "sl" ? tradeStopLoss : tradeTakeProfit);
    const basePrice = Number.isFinite(currentValue) && currentValue > 0
      ? currentValue
      : nearestValidPrice - direction * tickSize;
    const digits = selectedInstrument?.digits ?? 5;
    const nextPrice = (basePrice + direction * tickSize).toFixed(digits);
    if (field === "sl") tradeStopLoss = nextPrice;
    else tradeTakeProfit = nextPrice;
  }

  async function submitNewOrder(side?: "buy" | "sell"): Promise<void> {
    if (!selectedSymbol) {
      tradeError = "Выберите инструмент.";
      return;
    }
    const common = {
      symbol: selectedSymbol,
      volume: tradeVolume,
      ...(tradeStopLoss.trim() ? { stop_loss: tradeStopLoss.trim() } : {}),
      ...(tradeTakeProfit.trim() ? { take_profit: tradeTakeProfit.trim() } : {}),
      ...(newOrderComment.trim() ? { comment: newOrderComment.trim() } : {}),
    };

    if (newOrderType === "market") {
      if (!side) return;
      await submitTrade({
        operation: side === "buy" ? "market_buy" : "market_sell",
        ...common,
      });
      return;
    }

    if (!newOrderPrice.trim() || Number(newOrderPrice) <= 0) {
      tradeError = "Укажите цену отложенного ордера.";
      return;
    }
    await submitTrade({
      operation: "place_pending_order",
      ...common,
      side: newOrderType.startsWith("buy") ? "buy" : "sell",
      order_type: newOrderType.endsWith("limit") ? "limit" : "stop",
      price: newOrderPrice.trim(),
    });
  }

  async function submitMarketTrade(operation: "market_buy" | "market_sell"): Promise<void> {
    await submitTrade({
      operation,
      symbol: selectedSymbol,
      volume: tradeVolume,
      ...(tradeStopLoss.trim()
        ? { stop_loss: tradeStopLoss.trim() }
        : {}),
      ...(tradeTakeProfit.trim()
        ? { take_profit: tradeTakeProfit.trim() }
        : {}),
    });
  }

  async function submitPendingOrder(): Promise<void> {
    if (!pendingOrderPrice.trim()) {
      tradeError = "Укажите цену отложенной заявки.";
      return;
    }
    await submitTrade({
      operation: "place_pending_order",
      symbol: selectedSymbol,
      side: pendingSide,
      order_type: pendingOrderType,
      volume: tradeVolume,
      price: pendingOrderPrice.trim(),
      ...(tradeStopLoss.trim() ? { stop_loss: tradeStopLoss.trim() } : {}),
      ...(tradeTakeProfit.trim() ? { take_profit: tradeTakeProfit.trim() } : {}),
    });
  }

  function beginOrderEdit(order: Order): void {
    editingOrderId = order.id;
    editingOrderVolume = order.volume;
    editingOrderPrice = order.price;
    editingOrderStopLoss = order.stop_loss ?? "";
    editingOrderTakeProfit = order.take_profit ?? "";
  }

  async function saveOrderEdit(): Promise<void> {
    if (!editingOrderId) return;
    await submitTrade({
      operation: "modify_pending_order",
      order_id: editingOrderId,
      volume: editingOrderVolume,
      price: editingOrderPrice,
      stop_loss: editingOrderStopLoss.trim() || null,
      take_profit: editingOrderTakeProfit.trim() || null,
    });
    if (!tradeError && !tradeMessage.startsWith("Отклонено")) {
      editingOrderId = "";
    }
  }

  async function cancelPendingOrder(order: Order): Promise<void> {
    await submitTrade({
      operation: "cancel_pending_order",
      order_id: order.id,
    });
    if (!tradeError && editingOrderId === order.id) editingOrderId = "";
  }

  function beginPositionProtectionEdit(position: Position): void {
    editingPositionId = position.id;
    initialPositionStopLoss = position.stop_loss ?? "";
    initialPositionTakeProfit = position.take_profit ?? "";
    editingPositionStopLoss = initialPositionStopLoss;
    editingPositionTakeProfit = initialPositionTakeProfit;
  }

  async function savePositionProtectionEdit(): Promise<void> {
    if (!editingPositionId) return;

    const payload: Record<string, string | null> = {
      operation: "modify_position_protection",
      position_id: editingPositionId,
    };
    if (editingPositionStopLoss.trim() !== initialPositionStopLoss) {
      payload.stop_loss = editingPositionStopLoss.trim() || null;
    }
    if (editingPositionTakeProfit.trim() !== initialPositionTakeProfit) {
      payload.take_profit = editingPositionTakeProfit.trim() || null;
    }
    if (Object.keys(payload).length === 2) {
      tradeError = "Измените Stop Loss или Take Profit перед сохранением.";
      return;
    }

    await submitTrade(payload);
    if (!tradeError && !tradeMessage.startsWith("Отклонено")) {
      editingPositionId = "";
    }
  }

  async function closePosition(position: Position): Promise<void> {
    await submitTrade({
      operation: "close_position",
      position_id: position.id,
    });
  }

  async function toggleAccountTrading(): Promise<void> {
    if (!riskProfile) return;
    const enabled = !riskProfile.trading_enabled;
    if (enabled && !window.confirm(
      "Вы разрешаете MT Link отправлять торговые команды на этот счёт с использованием основного пароля MT5. Продолжить?"
    )) return;

    accountError = "";
    accountMessage = "";
    try {
      await fetch("/api/v1/csrf/", { credentials: "same-origin" });
      const csrfToken = readCookie("csrftoken");
      if (!csrfToken) throw new Error("Не удалось получить CSRF-токен.");

      const response = await fetch(
        `/api/v1/accounts/${selectedAccountId}/risk/trading/`,
        {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          body: JSON.stringify({ enabled, ...(enabled ? { confirm: true } : {}) }),
        },
      );
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.detail ?? "Не удалось изменить доступ к торговле.");
      }
      riskProfile = payload as RiskProfile;
      accountMessage = enabled
        ? "Торговля разрешена для этого счёта."
        : "Отправка новых торговых команд отключена.";
      await loadAccountData(selectedAccountId);
    } catch (error) {
      accountError = error instanceof Error
        ? error.message
        : "Не удалось изменить доступ к торговле.";
    }
  }

  async function toggleTradingHalt(): Promise<void> {
    if (!riskProfile) return;
    accountError = "";
    accountMessage = "";

    try {
      await fetch("/api/v1/csrf/", { credentials: "same-origin" });
      const csrfToken = readCookie("csrftoken");
      if (!csrfToken) throw new Error("Не удалось получить CSRF-токен.");

      const isHalted = riskProfile.is_halted;
      if (
        isHalted
        && riskProfile.halt_reason.toLowerCase().includes("unconfirmed")
        && !window.confirm(
          "Перед снятием блокировки необходимо сверить открытые позиции и историю сделок MT5. Вы выполнили сверку?"
        )
      ) return;

      const response = await fetch(
        `/api/v1/accounts/${selectedAccountId}/risk/${isHalted ? "resume" : "halt"}/`,
        {
          method: "POST",
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-CSRFToken": csrfToken,
          },
          body: JSON.stringify(
            isHalted ? {} : { reason: "Emergency stop from dashboard" },
          ),
        },
      );
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.detail ?? "Не удалось изменить состояние Risk Manager.");
      }
      riskProfile = payload as RiskProfile;
      accountMessage = riskProfile.is_halted
        ? "Новые входы заблокированы. Закрытие позиций остаётся доступным."
        : "Аварийная блокировка снята.";
      await loadAccountData(selectedAccountId);
    } catch (error) {
      accountError = error instanceof Error
        ? error.message
        : "Не удалось изменить состояние Risk Manager.";
    }
  }

  async function loadMT5Brokers(): Promise<void> {
    if (mt5BrokersLoaded || mt5BrokersLoading) return;

    mt5BrokersLoading = true;
    mt5BrokersError = "";
    try {
      const response = await fetch("/api/v1/brokers/", {
        credentials: "same-origin",
      });
      if (response.status === 401 || response.status === 403) {
        accountStatus = "auth";
        throw new Error("Сессия завершена. Войдите в платформу повторно.");
      }
      if (!response.ok) {
        throw new Error(await describeFailedResponse(response, "списка брокеров"));
      }
      mt5Brokers = await response.json() as Broker[];
      mt5BrokersLoaded = true;
    } catch (error) {
      mt5BrokersError = error instanceof Error
        ? error.message
        : "Не удалось загрузить список брокеров.";
    } finally {
      mt5BrokersLoading = false;
    }
  }

  function openMT5Form(): void {
    showMT5Form = !showMT5Form;
    accountError = "";
    accountMessage = "";
    if (showMT5Form) void loadMT5Brokers();
  }

  function apiErrorMessage(payload: Record<string, unknown>, fallback: string): string {
    if (typeof payload.detail === "string") return payload.detail;
    const collect = (value: unknown): string[] => {
      if (typeof value === "string") return [value];
      if (Array.isArray(value)) return value.flatMap(collect);
      if (value && typeof value === "object") {
        return Object.values(value as Record<string, unknown>).flatMap(collect);
      }
      return [];
    };
    return collect(payload).join(" ") || fallback;
  }

  async function testMT5Connection(accountId: string): Promise<void> {
    connectingAccountId = accountId;
    accountError = "";
    accountMessage = "";

    try {
      await fetch("/api/v1/csrf/", { credentials: "same-origin" });
      const csrfToken = readCookie("csrftoken");
      if (!csrfToken) throw new Error("Не удалось получить CSRF-токен.");

      const response = await fetch(
        `/api/v1/accounts/${accountId}/test-connection/`,
        {
          method: "POST",
          credentials: "same-origin",
          headers: { "X-CSRFToken": csrfToken },
        },
      );
      const payload = await response.json() as Record<string, unknown>;
      if (response.status === 401 || response.status === 403) {
        expireSession();
        throw new Error("Сессия завершена. Войдите в платформу повторно.");
      }
      if (!response.ok) {
        throw new Error(apiErrorMessage(payload, "Не удалось проверить соединение."));
      }

      const isConnected = payload.status === "connected";
      const connectionError = String(payload.error_message ?? `Подключение не установлено (${String(payload.error_code ?? "connection_failed")}).`);
      selectedAccountId = accountId;
      await loadAccounts();
      if (isConnected) {
        accountMessage = "MT5 подключён. Снимок счёта обновлён.";
      } else {
        accountError = connectionError;
      }
    } catch (error) {
      accountError = error instanceof Error
        ? error.message
        : "Ошибка проверки соединения MT5.";
    } finally {
      connectingAccountId = "";
    }
  }

  async function createMT5Account(): Promise<void> {
    if (!selectedMT5Broker || !selectedMT5Server?.tls_configured) {
      accountError = "Выберите брокера и торговый сервер с настроенным TLS Server Name (SNI).";
      return;
    }

    creatingMT5 = true;
    accountError = "";
    accountMessage = "";

    try {
      await fetch("/api/v1/csrf/", { credentials: "same-origin" });
      const csrfToken = readCookie("csrftoken");
      if (!csrfToken) throw new Error("Не удалось получить CSRF-токен.");

      const response = await fetch("/api/v1/accounts/", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: JSON.stringify({
          broker_id: selectedMT5Broker.id,
          server_id: selectedMT5Server.id,
          credentials: {
            login: mt5Login.trim(),
            password: mt5Password,
          },
        }),
      });
      const payload = await response.json() as Record<string, unknown>;
      if (response.status === 401 || response.status === 403) {
        expireSession();
        throw new Error("Сессия завершена. Войдите в платформу повторно.");
      }
      if (!response.ok) {
        throw new Error(apiErrorMessage(payload, "Не удалось добавить MT5-счёт."));
      }

      const accountId = String(payload.id ?? "");
      if (!accountId) throw new Error("API не вернул идентификатор счёта.");
      showMT5Form = false;
      selectedAccountId = accountId;
      mt5Password = "";
      mt5BrokerInput = "";
      mt5ServerId = "";
      accountMessage = "Счёт сохранён. Проверяю подключение к торговому серверу MT5…";
      await testMT5Connection(accountId);
    } catch (error) {
      accountError = error instanceof Error
        ? error.message
        : "Ошибка добавления MT5-счёта.";
    } finally {
      mt5Password = "";
      creatingMT5 = false;
    }
  }

  async function deleteSelectedAccount(): Promise<void> {
    if (!selectedAccountId || deletingAccount) return;

    deletingAccount = true;
    deleteAccountError = "";
    try {
      await fetch("/api/v1/csrf/", { credentials: "same-origin" });
      const csrfToken = readCookie("csrftoken");
      if (!csrfToken) throw new Error("Не удалось получить CSRF-токен.");

      const response = await fetch(`/api/v1/accounts/${selectedAccountId}/`, {
        method: "DELETE",
        credentials: "same-origin",
        headers: { "X-CSRFToken": csrfToken },
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => ({})) as Record<string, unknown>;
        throw new Error(apiErrorMessage(payload, "Не удалось удалить счёт."));
      }

      showDeleteAccountConfirm = false;
      showAccountSettings = false;
      showMT5Form = false;
      await loadAccounts();
    } catch (error) {
      deleteAccountError = error instanceof Error
        ? error.message
        : "Не удалось удалить счёт.";
    } finally {
      deletingAccount = false;
    }
  }

  async function createDemoAccount(): Promise<void> {
    creatingDemo = true;
    accountError = "";

    try {
      await fetch("/api/v1/csrf/", { credentials: "same-origin" });
      const csrfToken = readCookie("csrftoken");
      if (!csrfToken) {
        throw new Error("Не удалось получить CSRF-токен. Обновите страницу и войдите повторно.");
      }

      const response = await fetch("/api/v1/accounts/demo/", {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "Content-Type": "application/json",
          "X-CSRFToken": csrfToken,
        },
        body: "{}",
      });

      if (response.status === 401 || response.status === 403) {
        expireSession();
        throw new Error("Сессия завершена. Войдите в платформу повторно.");
      }
      if (!response.ok) {
        throw new Error("Не удалось создать демо-счёт.");
      }

      await loadAccounts();
    } catch (error) {
      accountError = error instanceof Error ? error.message : "Ошибка создания демо-счёта.";
    } finally {
      creatingDemo = false;
    }
  }

  onMount(() => {
    window.addEventListener("popstate", syncPageFromHistory);
    return () => window.removeEventListener("popstate", syncPageFromHistory);
  });

  onMount(async () => {
    restoreTerminalPreferences();
    try {
      const response = await fetch("/api/v1/ready/");
      if (!response.ok) throw new Error("API is not ready");
      const payload: { database?: string } = await response.json();
      apiStatus = "online";
      databaseStatus = payload.database === "available" ? "online" : "error";
    } catch {
      apiStatus = "error";
      databaseStatus = "error";
    }

    const requestedPage = new URLSearchParams(window.location.search).get("page");
    activePage = requestedPage === "profile" || requestedPage === "advisors"
      ? requestedPage
      : "terminal";

    const authenticated = await restoreSession();
    if (authenticated) {
      restoreAdvisorTabPreferences();
      await loadUserPreferences();
      await loadAdvisorLibrary();
      await loadAccounts();
      await loadAdvisorRuns();
    }
  });

  $effect(() => {
    const ready = authState === "authenticated";
    if (!ready) return;
    let cancelled = false;
    let timer: number | undefined;
    const poll = async (): Promise<void> => {
      await loadAdvisorRuns();
      if (!cancelled) timer = window.setTimeout(() => void poll(), 3000);
    };
    void poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  });

  $effect(() => {
    const ready = authState === "authenticated"
      && activePage === "terminal"
      && activePanel === "advisor";
    if (!ready) return;
    let cancelled = false;
    let timer: number | undefined;
    const poll = async (): Promise<void> => {
      await loadAdvisorLogs(false, true);
      if (!cancelled) timer = window.setTimeout(() => void poll(), 3000);
    };
    void poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  });

  $effect(() => {
    const accountId = selectedAccountId;
    const ready = !monitorLoading && authState === "authenticated";
    if (!accountId || !ready) return;
    let cancelled = false;
    let timer: number | undefined;
    const sync = async (): Promise<void> => {
      try {
        await syncTerminalState(accountId, () => !cancelled);
        if (!cancelled) terminalSyncError = "";
      } catch (error) {
        if (!cancelled) terminalSyncError = error instanceof Error
          ? error.message : "Ошибка синхронизации терминала.";
      } finally {
        if (!cancelled) timer = window.setTimeout(() => void sync(), 5000);
      }
    };
    terminalSyncError = "";
    timer = window.setTimeout(() => void sync(), 5000);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  });

  $effect(() => {
    const accountId = selectedAccountId;
    const symbol = selectedSymbol;
    const selectedTimeframe = timeframe;
    const ready = authState === "authenticated" && activePage === "terminal";
    if (!accountId || !symbol || !ready) return;

    let cancelled = false;
    let timer: number | undefined;
    const touch = async (): Promise<void> => {
      try {
        await keepMarketBarsActive(accountId, symbol, selectedTimeframe);
      } catch {
        // Activity pings are best-effort; the live quote stream remains independent.
      }
      if (!cancelled) timer = window.setTimeout(() => void touch(), 60000);
    };
    timer = window.setTimeout(() => void touch(), 60000);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  });

  $effect(() => {
    const accountId = selectedAccountId;
    const symbols = liveStreamSymbols;
    const watchSymbols = activeSymbols;
    const adapterKey = activeAccount?.broker.adapter_key ?? "";
    if (!accountId || symbols.length === 0) {
      stopMarketStream();
      return;
    }
    startMarketStream(accountId, symbols, watchSymbols, adapterKey);
    return stopMarketStream;
  });
</script>

<svelte:head>
  <title>MT Link — торговая платформа</title>
  <meta
    name="description"
    content="MT Link — платформа управления торговыми счетами и Python-стратегиями."
  />
</svelte:head>

{#if authState === "checking"}
  <div class="terminal-shell">
    <div class="terminal-state">
      <span class="terminal-spinner"></span>
      <strong>Проверяем сессию MT Link…</strong>
      <p>Определяем, выполнена ли авторизация в платформе.</p>
    </div>
  </div>
{:else if authState === "anonymous"}
  <div class="terminal-shell">
    <div class="terminal-state">
      <span class="terminal-state-icon">◈</span>
      <strong>{authMode === "login" ? "Вход в MT Link" : "Регистрация в MT Link"}</strong>
      <p>
        {#if authMode === "login"}
          Войдите по имени пользователя и паролю.
        {:else}
          Создайте учётную запись MT Link. Регистрация открытая; административные права выдаются отдельно.
        {/if}
      </p>
      <form class="auth-card" onsubmit={(event) => { event.preventDefault(); void submitAuth(); }}>
        <label class="filter-field">
          <span>Имя пользователя</span>
          <input
            type="text"
            autocomplete="username"
            placeholder="username"
            value={authUsername}
            oninput={(event) => { authUsername = event.currentTarget.value; }}
            required
          />
        </label>
        <label class="filter-field">
          <span>Пароль</span>
          <input
            type="password"
            autocomplete={authMode === "login" ? "current-password" : "new-password"}
            placeholder="пароль"
            value={authPassword}
            oninput={(event) => { authPassword = event.currentTarget.value; }}
            required
          />
        </label>
        {#if authMode === "register"}
          <label class="filter-field">
            <span>Повторите пароль</span>
            <input
              type="password"
              autocomplete="new-password"
              placeholder="повторите пароль"
              value={authPasswordConfirm}
              oninput={(event) => { authPasswordConfirm = event.currentTarget.value; }}
              required
            />
          </label>
        {/if}
        {#if authError}
          <p class="inline-error auth-feedback">{authError}</p>
        {/if}
        {#if authMessage}
          <p class="inline-success auth-feedback">{authMessage}</p>
        {/if}
        <div class="button-row auth-actions">
          <button class="primary-button" type="submit" disabled={authSubmitting}>
            {authSubmitting ? "Подождите…" : authMode === "login" ? "Войти" : "Зарегистрироваться"}
          </button>
          <button class="secondary-button" type="button" onclick={toggleAuthMode} disabled={authSubmitting}>
            {authMode === "login" ? "Нет аккаунта? Зарегистрироваться" : "Уже есть аккаунт? Войти"}
          </button>
        </div>
      </form>
    </div>
  </div>
{:else}
<div class="terminal-shell">
  <header class="terminal-topbar">
    <a class="terminal-brand" href="/" aria-label="MT Link">
      <span class="brand-mark">M</span>
      <span><strong>MT Link</strong><small>WEB TRADING TERMINAL</small></span>
    </a>
    <button
      class:active={activePage === "advisors"}
      class="advisor-nav-button"
      type="button"
      onclick={() => navigateToPage("advisors")}
    >Советники</button>
    <div class="terminal-context">
      <label class="terminal-select">
        <span>Брокер</span>
        <select value={activeAccount?.broker.slug ?? ""} onchange={handleBrokerChange} disabled={availableBrokers.length === 0}>
          {#each availableBrokers as broker (broker.slug)}
            <option value={broker.slug}>{broker.name}</option>
          {/each}
        </select>
      </label>
      <label class="terminal-select account-select">
        <span>Торговый счёт</span>
        <select value={selectedAccountId} onchange={handleAccountChange} disabled={brokerAccounts.length === 0}>
          {#each brokerAccounts as account (account.id)}
            <option value={account.id}>{account.name} · {account.external_id || account.environment.toUpperCase()}</option>
          {/each}
        </select>
      </label>
    </div>
    <div class="terminal-topbar-right">
      {#if activeAccount}
        <span class={activeAccount.connection_status === "connected" ? "connection-badge connected" : "connection-badge"}>
          <span class="connection-dot"></span>
          {activeAccount.connection_status === "connected" ? "Подключён" : activeAccount.connection_status}
        </span>
        <span class="terminal-updated">Обновлено: {formatDateTime(quoteUpdatedAt || activeAccount.snapshot?.observed_at)}</span>
      {:else}
        <span class="connection-badge">Нет подключённого счёта</span>
      {/if}
      {#if terminalSyncError}<span class="inline-error" role="alert">{terminalSyncError}</span>{/if}
      <span class={"status-pill " + getStatusClass(apiStatus)}>API {apiStatus === "online" ? "●" : "○"}</span>
      <span class={"status-pill " + getStatusClass(databaseStatus)}>DB {databaseStatus === "online" ? "●" : "○"}</span>
      <span class={"status-pill " + getStatusClass(gatewayStatus)}>GW {gatewayStatus === "online" ? "●" : "○"}</span>
      {#if currentUser}
        <a class="terminal-user" href="/?page=profile" title="Открыть профиль и настройки">{currentUser.username}</a>
        <button class="terminal-logout-button" type="button" title="Выйти из учётной записи" onclick={logout}>Выйти</button>
        {#if logoutError}
          <span class="inline-error terminal-logout-error" role="alert" title={logoutError}>{logoutError}</span>
        {/if}
      {/if}
      {#if currentUser?.is_staff}
        <a class="terminal-admin-link" href="/admin/" aria-label="Администрирование">⚙</a>
      {/if}
    </div>
  </header>

  <main class="terminal-main">
    {#if activePage === "advisors"}
      <section class="advisor-library-page">
        <div class="advisor-library-heading">
          <div>
            <span class="eyebrow">MT LINK · STRATEGIES</span>
            <h1>Советники</h1>
            <p>Исходники, версии и пользовательские конфигурации.</p>
          </div>
          <div class="advisor-library-heading-actions">
            <button class="secondary-button" type="button" onclick={() => navigateToPage("terminal")}>
              ← Вернуться в терминал
            </button>
            <button class="primary-button" type="button" onclick={openAdvisorAddDialog}>
              Загрузить файл .adv
            </button>
          </div>
        </div>

        <nav class="advisor-page-tabs" aria-label="Разделы советников">
          <button
            class:active={advisorPageTab === "library"}
            type="button"
            onclick={() => { advisorPageTab = "library"; }}
          >Библиотека <span>{advisorScripts.length}</span></button>
          <button
            class:active={advisorPageTab === "instances"}
            type="button"
            onclick={() => { advisorPageTab = "instances"; }}
          >Экземпляры <span>{advisorInstances.length}</span></button>
        </nav>

        {#if advisorLibraryError && !advisorAddOpen}
          <p class="inline-error advisor-library-page-error" role="alert">{advisorLibraryError}</p>
        {/if}
        {#if advisorInstanceError && !advisorInstanceDialogOpen}
          <p class="inline-error advisor-library-page-error" role="alert">{advisorInstanceError}</p>
        {/if}
        {#if advisorLibraryLoading}
          <div class="advisor-library-loading"><span class="terminal-spinner"></span><span>Загрузка каталога…</span></div>
        {:else if advisorPageTab === "library"}
          <section class="advisor-library-table-card">
            <div class="advisor-library-table-heading">
              <strong>Версии советников</strong>
              <span>{advisorScripts.length}</span>
            </div>
            <div class="quote-table-wrap">
              <table class="quote-table advisor-library-table">
                <thead>
                  <tr>
                    <th>Название советника</th>
                    <th>Версия</th>
                    <th>Дата добавления</th>
                    <th aria-label="Действия"></th>
                  </tr>
                </thead>
                <tbody>
                  {#each advisorScripts as advisor (advisor.id)}
                    <tr>
                      <td class="advisor-library-name">{advisor.name}</td>
                      <td><span class="advisor-version-badge">{advisor.version}</span></td>
                      <td>{new Date(advisor.created_at).toLocaleString("ru-RU")}</td>
                      <td class="advisor-library-actions">
                        <button
                          class="secondary-button advisor-instance-create-button"
                          type="button"
                          onclick={() => openAdvisorInstanceDialog(advisor)}
                        >Создать экземпляр</button>
                        <button
                          class="advisor-delete-button"
                          type="button"
                          aria-label={"Удалить советник " + advisor.name}
                          title="Удалить версию"
                          onclick={() => void deleteAdvisor(advisor)}
                          disabled={deletingAdvisorId !== "" || advisorLibrarySaving}
                        >
                          <svg viewBox="0 0 24 24" aria-hidden="true">
                            <path d="M4 7h16M9 7V4h6v3m-9 0 1 13h10l1-13M10 11v5m4-5v5" />
                          </svg>
                        </button>
                      </td>
                    </tr>
                  {:else}
                    <tr>
                      <td class="table-empty advisor-library-empty" colspan="4">
                        Библиотека пуста. Нажмите «Загрузить файл .adv», чтобы добавить исходник советника.
                      </td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
          </section>
        {:else}
          <section class="advisor-library-table-card">
            <div class="advisor-library-table-heading">
              <strong>Мои экземпляры</strong>
              <span>{advisorInstances.length}</span>
            </div>
            <div class="quote-table-wrap">
              <table class="quote-table advisor-library-table">
                <thead>
                  <tr>
                    <th>Имя экземпляра</th>
                    <th>Советник · версия</th>
                    <th>Изменён</th>
                    <th aria-label="Действия"></th>
                  </tr>
                </thead>
                <tbody>
                  {#each advisorInstances as instance (instance.id)}
                    <tr>
                      <td class="advisor-library-name">{instance.name}</td>
                      <td>{instance.advisor_name} <span class="advisor-version-badge">{instance.advisor_version}</span></td>
                      <td>{new Date(instance.updated_at).toLocaleString("ru-RU")}</td>
                      <td class="advisor-library-actions">
                        <button
                          class="secondary-button advisor-instance-create-button"
                          type="button"
                          onclick={() => {
                            const script = advisorScripts.find((item) => item.id === instance.advisor_script_id);
                            if (script) openAdvisorInstanceDialog(script, instance);
                          }}
                        >Настроить</button>
                        <button
                          class="advisor-delete-button"
                          type="button"
                          aria-label={"Удалить экземпляр " + instance.name}
                          title="Удалить экземпляр"
                          onclick={() => void deleteAdvisorInstance(instance)}
                        >
                          <svg viewBox="0 0 24 24" aria-hidden="true">
                            <path d="M4 7h16M9 7V4h6v3m-9 0 1 13h10l1-13M10 11v5m4-5v5" />
                          </svg>
                        </button>
                      </td>
                    </tr>
                  {:else}
                    <tr>
                      <td class="table-empty advisor-library-empty" colspan="4">
                        Экземпляров пока нет. Откройте вкладку версий советников и нажмите «Создать экземпляр».
                      </td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
          </section>
        {/if}
      </section>
    {:else if activePage === "profile"}
      <section class="user-profile-page">
        <div class="user-profile-heading">
          <div>
            <span class="eyebrow">MT LINK · ACCOUNT</span>
            <h1>Профиль и настройки</h1>
            <p>Управляйте параметрами рабочего пространства.</p>
          </div>
          <a class="secondary-button" href="/">← Вернуться в терминал</a>
        </div>

        <div class="user-profile-grid">
          <section class="user-profile-card">
            <div class="user-profile-identity">
              <span class="user-profile-avatar">{currentUser?.username.slice(0, 1).toUpperCase()}</span>
              <div>
                <span class="user-profile-label">УЧЁТНАЯ ЗАПИСЬ</span>
                <h2>{currentUser?.username}</h2>
                <p>{currentUser?.is_staff ? "Администратор MT Link" : "Пользователь MT Link"}</p>
              </div>
            </div>
            <dl class="user-profile-details">
              <div><dt>Имя пользователя</dt><dd>@{currentUser?.username}</dd></div>
              <div>
                <dt>Дата регистрации</dt>
                <dd>{currentUser?.date_joined ? new Date(currentUser.date_joined).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" }) : "—"}</dd>
              </div>
              <div><dt>Права доступа</dt><dd>{currentUser?.is_staff ? "Администратор" : "Стандартный доступ"}</dd></div>
            </dl>
          </section>

          <section class="user-settings-card">
            <div class="user-settings-heading">
              <div>
                <span class="user-profile-label">РАБОЧЕЕ ПРОСТРАНСТВО</span>
                <h2>Настройки терминала</h2>
                <p>Параметры по умолчанию для графиков и рыночной панели.</p>
              </div>
            </div>

            {#if settingsLoading}
              <div class="user-settings-loading"><span class="terminal-spinner"></span><span>Загрузка настроек…</span></div>
            {:else}
              <form class="user-settings-form" onsubmit={(event) => { event.preventDefault(); void saveUserPreferences(); }}>
                <label class="user-setting-row">
                  <span>
                    <strong>Таймфрейм по умолчанию</strong>
                    <small>Используется при открытии нового графика.</small>
                  </span>
                  <select class="user-setting-select" bind:value={userPreferences.default_timeframe}>
                    <option value="M1">M1</option>
                    <option value="M5">M5</option>
                    <option value="M15">M15</option>
                    <option value="M30">M30</option>
                    <option value="H1">H1</option>
                    <option value="H4">H4</option>
                    <option value="D1">D1</option>
                  </select>
                </label>
                <label class="user-setting-row">
                  <span>
                    <strong>Тип графика по умолчанию</strong>
                    <small>Стиль новых графиков.</small>
                  </span>
                  <select class="user-setting-select" bind:value={userPreferences.default_chart_type}>
                    <option value="candles">Свечи</option>
                    <option value="line">Линия</option>
                    <option value="bars">Бары</option>
                  </select>
                </label>
                <label class="user-setting-row user-setting-toggle">
                  <span>
                    <strong>Показывать Market Watch</strong>
                    <small>Рыночная панель со списком инструментов.</small>
                  </span>
                  <input type="checkbox" bind:checked={userPreferences.show_market_watch} />
                </label>

                {#if settingsError}<p class="inline-error" role="alert">{settingsError}</p>{/if}
                {#if settingsMessage}<p class="inline-success" role="status">{settingsMessage}</p>{/if}
                <div class="user-settings-actions">
                  <button class="primary-button" type="submit" disabled={settingsSaving}>
                    {settingsSaving ? "Сохранение…" : "Сохранить настройки"}
                  </button>
                  <button class="secondary-button" type="button" onclick={() => void loadUserPreferences()} disabled={settingsSaving}>
                    Сбросить несохранённые изменения
                  </button>
                </div>
              </form>
            {/if}
          </section>
        </div>
      </section>
    {:else if accountStatus === "loading"}
      <div class="terminal-state"><span class="terminal-spinner"></span><strong>Подключение к MT Link…</strong><p>Загружаем торговые счета и состояние шлюза.</p></div>
    {:else if accountStatus === "error"}
      <div class="terminal-state error-state">
        <strong>Не удалось загрузить рабочее пространство</strong>
        <p>{accountError}</p>
        <button class="primary-button" onclick={loadAccounts}>Повторить</button>
      </div>
    {:else if accounts.length === 0}
      <section class="terminal-onboarding">
        <div class="terminal-onboarding-copy">
          <span class="eyebrow">MT LINK · WORKSPACE</span>
          <h1>Подключите торговый счёт</h1>
          <p>Добавьте поддерживаемый счёт или создайте демонстрационный. Подключение и проверка выполняются в рамках текущего рабочего пространства.</p>
          <div class="button-row">
            <button class="primary-button" onclick={openMT5Form}>{showMT5Form ? "Скрыть форму MT5" : "Подключить MT5"}</button>
            <button class="secondary-button" onclick={createDemoAccount} disabled={creatingDemo}>{creatingDemo ? "Создание…" : "Создать демо-счёт"}</button>
          </div>
          {#if accountMessage}<p class="inline-success">{accountMessage}</p>{/if}
          {#if accountError}<p class="inline-error">{accountError}</p>{/if}
        </div>
        <div class="terminal-onboarding-symbol" aria-hidden="true">M</div>
      </section>
      {#if showMT5Form}
        <form
          class="mt5-form"
          onsubmit={(event) => {
            event.preventDefault();
            void createMT5Account();
          }}
        >
          <div class="mt5-form-heading">
            <div>
              <strong>Подключение торгового счёта MT5</strong>
              <p>Выберите брокера и торговый сервер, затем укажите данные счёта.</p>
            </div>
          </div>
          <div class="mt5-form-grid">
            {#if mt5BrokersLoading}
              <p class="form-note">Загрузка списка брокеров…</p>
            {:else if mt5BrokersError}
              <div class="mt5-server-field">
                <p class="inline-error">{mt5BrokersError}</p>
                <button class="secondary-button" type="button" onclick={() => void loadMT5Brokers()}>Повторить загрузку</button>
              </div>
            {:else if mt5BrokerOptions.length === 0}
              <p class="inline-error mt5-server-field">Нет активных MT5-брокеров. Добавление и настройка брокеров выполняются администратором.</p>
            {:else}
              <label class="filter-field mt5-server-field">
                <span>Брокер</span>
                <input
                  bind:value={mt5BrokerInput}
                  list="mt5-broker-options"
                  autocomplete="off"
                  placeholder="Начните вводить название брокера"
                  oninput={() => (mt5ServerId = "")}
                  required
                />
                <datalist id="mt5-broker-options">
                  {#each mt5BrokerOptions as broker (broker.id)}
                    <option value={mt5BrokerOptionLabel(broker)}></option>
                  {/each}
                </datalist>
              </label>
              {#if selectedMT5Broker}
                <label class="filter-field mt5-server-field">
                  <span>Торговый сервер</span>
                  <select bind:value={mt5ServerId} required>
                    <option value="">Выберите сервер</option>
                    {#each mt5ServerOptions as server (server.id)}
                      <option value={server.id} disabled={!server.tls_configured}>
                        {server.name} · {server.is_demo ? "Demo" : "Real"}{server.is_default ? " · по умолчанию" : ""}{server.tls_configured ? "" : " · SNI не настроен"}
                      </option>
                    {/each}
                  </select>
                </label>
                {#if mt5ServerOptions.length === 0}
                  <p class="inline-error mt5-server-field">У этого брокера нет активных торговых серверов. Обратитесь к администратору.</p>
                {:else if !mt5ServerOptions.some((server) => server.tls_configured)}
                  <p class="inline-error mt5-server-field">Для серверов этого брокера не настроен TLS Server Name (SNI). Администратор должен заполнить его в Django Admin → Brokers → Servers.</p>
                {:else}
                  <p class="form-note mt5-server-field">Серверы без настроенного SNI недоступны для выбора. Среда Demo/Real определяется настройкой сервера.</p>
                {/if}
              {:else if mt5BrokerInput.trim()}
                <p class="form-note mt5-server-field">Выберите брокера из списка существующих MT5-интеграций.</p>
              {/if}
            {/if}
            <label class="filter-field">
              <span>Логин счёта MT5</span>
              <input bind:value={mt5Login} inputmode="numeric" pattern="[0-9]+" maxlength="20" autocomplete="username" required />
            </label>
            <label class="filter-field">
              <span>Пароль основного счёта MT5</span>
              <input bind:value={mt5Password} type="password" maxlength="256" autocomplete="new-password" required />
            </label>
          </div>
          <p class="form-note">Используется основной пароль MT5 с торговыми полномочиями. Пароль шифруется сервером и не отображается повторно. После проверки соединения торговля остаётся выключенной до отдельного разрешения.</p>
          <div class="button-row mt5-actions">
            <button class="primary-button" type="submit" disabled={creatingMT5 || !mt5Password || !mt5Login.trim() || !selectedMT5Broker || !selectedMT5Server?.tls_configured}>
              {creatingMT5 ? "Подключение…" : "Сохранить и проверить"}
            </button>
            <button class="secondary-button" type="button" onclick={() => (showMT5Form = false)} disabled={creatingMT5}>
              Отмена
            </button>
          </div>
        </form>
      {/if}
    {:else}
      <div class="terminal-account-actions">
        <div class="terminal-account-summary">
          <span class="account-broker">{activeAccount?.broker.name} · {activeAccount?.environment.toUpperCase()}</span>
          <strong>{activeAccount?.name}</strong>
          <span>Баланс {formatMoney(activeAccount?.snapshot?.balance, activeAccount?.currency || "USD")} · Equity {formatMoney(activeAccount?.snapshot?.equity, activeAccount?.currency || "USD")} · Свободная маржа {formatMoney(activeAccount?.snapshot?.free_margin, activeAccount?.currency || "USD")}</span>
        </div>
        <div class="terminal-account-controls">
          <button
            class:active={showMT5Form}
            class="terminal-icon-button account-add-button"
            type="button"
            aria-label="Подключить счёт"
            title="Подключить счёт"
            onclick={openMT5Form}
            disabled={creatingMT5}
          >+</button>
          <button class="secondary-button" type="button" onclick={() => (showAccountSettings = true)} disabled={!riskProfile}>⚙ Настройки</button>
          {#if riskProfile}
            <button
              class={riskProfile.trading_enabled ? "secondary-button" : "primary-button"}
              type="button"
              onclick={toggleAccountTrading}
              disabled={tradeSubmitting}
            >{riskProfile.trading_enabled ? "Отключить торговлю" : "Разрешить торговлю"}</button>
            <button
              class={riskProfile.is_halted ? "secondary-button" : "danger-button"}
              type="button"
              onclick={toggleTradingHalt}
              disabled={tradeSubmitting}
            >{riskProfile.is_halted ? "Возобновить входы" : "Аварийная остановка"}</button>
          {/if}
          <button
            class="account-delete-button"
            type="button"
            aria-label="Удалить счёт"
            title="Удалить счёт"
            onclick={() => {
              deleteAccountError = "";
              showDeleteAccountConfirm = true;
            }}
            disabled={deletingAccount}
          >
            <svg viewBox="0 0 24 24" aria-hidden="true">
              <path d="M4 7h16M9 7V4h6v3m-9 0 1 13h10l1-13M10 11v5m4-5v5" />
            </svg>
          </button>
          <button class="secondary-button" type="button" onclick={createDemoAccount} disabled={creatingDemo}>
            {creatingDemo ? "Создание…" : "Добавить Demo"}
          </button>
        </div>
      </div>
      {#if accountMessage}<p class="inline-success terminal-message">{accountMessage}</p>{/if}
      {#if accountError}<p class="inline-error terminal-message">{accountError}</p>{/if}
      {#if showMT5Form}
        <form
          class="mt5-form"
          onsubmit={(event) => {
            event.preventDefault();
            void createMT5Account();
          }}
        >
          <div class="mt5-form-heading">
            <div>
              <strong>Подключение торгового счёта MT5</strong>
              <p>Выберите брокера и торговый сервер, затем укажите данные счёта.</p>
            </div>
          </div>
          <div class="mt5-form-grid">
            {#if mt5BrokersLoading}
              <p class="form-note">Загрузка списка брокеров…</p>
            {:else if mt5BrokersError}
              <div class="mt5-server-field">
                <p class="inline-error">{mt5BrokersError}</p>
                <button class="secondary-button" type="button" onclick={() => void loadMT5Brokers()}>Повторить загрузку</button>
              </div>
            {:else if mt5BrokerOptions.length === 0}
              <p class="inline-error mt5-server-field">Нет активных MT5-брокеров. Добавление и настройка брокеров выполняются администратором.</p>
            {:else}
              <label class="filter-field mt5-server-field">
                <span>Брокер</span>
                <input
                  bind:value={mt5BrokerInput}
                  list="mt5-broker-options"
                  autocomplete="off"
                  placeholder="Начните вводить название брокера"
                  oninput={() => (mt5ServerId = "")}
                  required
                />
                <datalist id="mt5-broker-options">
                  {#each mt5BrokerOptions as broker (broker.id)}
                    <option value={mt5BrokerOptionLabel(broker)}></option>
                  {/each}
                </datalist>
              </label>
              {#if selectedMT5Broker}
                <label class="filter-field mt5-server-field">
                  <span>Торговый сервер</span>
                  <select bind:value={mt5ServerId} required>
                    <option value="">Выберите сервер</option>
                    {#each mt5ServerOptions as server (server.id)}
                      <option value={server.id} disabled={!server.tls_configured}>
                        {server.name} · {server.is_demo ? "Demo" : "Real"}{server.is_default ? " · по умолчанию" : ""}{server.tls_configured ? "" : " · SNI не настроен"}
                      </option>
                    {/each}
                  </select>
                </label>
                {#if mt5ServerOptions.length === 0}
                  <p class="inline-error mt5-server-field">У этого брокера нет активных торговых серверов. Обратитесь к администратору.</p>
                {:else if !mt5ServerOptions.some((server) => server.tls_configured)}
                  <p class="inline-error mt5-server-field">Для серверов этого брокера не настроен TLS Server Name (SNI). Администратор должен заполнить его в Django Admin → Brokers → Servers.</p>
                {:else}
                  <p class="form-note mt5-server-field">Серверы без настроенного SNI недоступны для выбора. Среда Demo/Real определяется настройкой сервера.</p>
                {/if}
              {:else if mt5BrokerInput.trim()}
                <p class="form-note mt5-server-field">Выберите брокера из списка существующих MT5-интеграций.</p>
              {/if}
            {/if}
            <label class="filter-field">
              <span>Логин счёта MT5</span>
              <input bind:value={mt5Login} inputmode="numeric" pattern="[0-9]+" maxlength="20" autocomplete="username" required />
            </label>
            <label class="filter-field">
              <span>Пароль основного счёта MT5</span>
              <input bind:value={mt5Password} type="password" maxlength="256" autocomplete="new-password" required />
            </label>
          </div>
          <p class="form-note">Используется основной пароль MT5 с торговыми полномочиями. Пароль шифруется сервером и не отображается повторно. После проверки соединения торговля остаётся выключенной до отдельного разрешения.</p>
          <div class="button-row mt5-actions">
            <button class="primary-button" type="submit" disabled={creatingMT5 || !mt5Password || !mt5Login.trim() || !selectedMT5Broker || !selectedMT5Server?.tls_configured}>
              {creatingMT5 ? "Подключение…" : "Сохранить и проверить"}
            </button>
            <button class="secondary-button" type="button" onclick={() => (showMT5Form = false)} disabled={creatingMT5}>
              Отмена
            </button>
          </div>
        </form>
      {/if}

      <div class="terminal-workspace">
        <section class="terminal-chart-panel">
          <div class="chart-tabs" role="tablist" aria-label="Открытые графики">
            {#each chartTabs as chartTab (chartTab.id)}
              <div class={activeChartId === chartTab.id ? "chart-tab active" : "chart-tab"}>
                <button class="chart-tab-select" role="tab" aria-selected={activeChartId === chartTab.id} onclick={() => selectChartTab(chartTab.id)}>{chartTab.symbol}</button>
                {#if chartTabs.length > 1}
                  <button class="chart-tab-close" aria-label={"Закрыть график " + chartTab.symbol} onclick={() => closeChartTab(chartTab.id)}>×</button>
                {/if}
              </div>
            {/each}
            <button class="chart-tab-add" aria-label="Добавить график" title="Добавить график" onclick={addChartTab} disabled={quotes.length === 0}>+</button>
          </div>
          <div class="chart-toolbar">
            <label class="filter-field chart-timeframe">
              <select aria-label="Таймфрейм" value={timeframe} onchange={setChartTimeframe}>
                <option value="M1">M1</option><option value="M5">M5</option><option value="M15">M15</option>
                <option value="M30">M30</option><option value="H1">H1</option><option value="H4">H4</option><option value="D1">D1</option>
              </select>
            </label>
            <div class="chart-type-switch" aria-label="Вид графика">
              <button class:active={chartType === "candles"} onclick={() => setChartType("candles")}>Свечи</button>
              <button class:active={chartType === "bars"} onclick={() => setChartType("bars")}>Бары</button>
              <button class:active={chartType === "line"} onclick={() => setChartType("line")}>Линия</button>
            </div>
            <button
              class:active={newOrderOpen}
              class="new-order-trigger"
              type="button"
              disabled={!selectedSymbol || !selectedQuote}
              onclick={openNewOrder}
            >New Order</button>
            {#if activeChartTab?.advisorInstanceId}
              <button
                class:active={activeAdvisorRun !== null}
                class="auto-mode-toggle"
                type="button"
                aria-pressed={activeAdvisorRun !== null}
                disabled={advisorRunBusy || activeAdvisorRun?.status === "stopping" || !activeAccount || !selectedInstrument}
                title={activeAdvisorRun
                  ? `Советник: ${activeAdvisorRun.status}`
                  : "Запустить советник в изолированном контейнере"}
                onclick={() => void toggleActiveAdvisorAuto()}
              >{advisorRunBusy ? "…" : activeAdvisorRun?.status === "starting" || activeAdvisorRun?.status === "queued" ? "Auto…" : "Auto"}</button>
            {/if}
            {#if advisorRunError}<span class="inline-error" role="alert">{advisorRunError}</span>{/if}
            {#if barsSynthetic}<span class="synthetic-badge chart-synthetic-indicator">DEMO · SYNTHETIC</span>{/if}
            <div class="chart-zoom">
              <button aria-label="Уменьшить масштаб" onclick={() => zoomChart(-0.2)} disabled={chartScale <= 0.6}>−</button>
              <span>{Math.round(chartScale * 100)}%</span>
              <button aria-label="Увеличить масштаб" onclick={() => zoomChart(0.2)} disabled={chartScale >= 2.4}>+</button>
            </div>
            <button class="secondary-button advisor-picker-trigger" type="button" onclick={() => activeChartTab?.advisorInstanceId ? void openAdvisorAssignment() : void openAdvisorScriptPickerForChart()}>
              {activeAdvisor?.name ?? (activeChartTab?.advisorInstanceId ? "Советник назначен" : "Добавить советник")}
            </button>
          </div>
          {#if advisorScriptPickerOpen}
            <div class="account-modal-backdrop" role="presentation" onclick={(event) => {
              if (event.target === event.currentTarget) {
                advisorScriptPickerOpen = false;
                advisorInstanceTargetChartId = "";
              }
            }}>
              <section class="account-modal advisor-library-modal" role="dialog" aria-modal="true" aria-labelledby="advisor-script-picker-title">
                <header class="account-modal-header">
                  <div>
                    <strong id="advisor-script-picker-title">Создать экземпляр для {selectedSymbol}</strong>
                    <span>Выберите версию советника. После настройки экземпляр будет назначен на эту вкладку.</span>
                  </div>
                  <button type="button" aria-label="Закрыть окно" onclick={() => { advisorScriptPickerOpen = false; advisorInstanceTargetChartId = ""; }}>×</button>
                </header>
                {#if advisorLibraryLoading}
                  <p class="form-note">Загрузка библиотеки…</p>
                {:else if advisorScripts.length === 0}
                  <p class="form-note">В библиотеке пока нет загруженных версий. Сначала добавьте файл .adv в разделе «Советники».</p>
                  <div class="account-modal-actions">
                    <button class="primary-button" type="button" onclick={() => { advisorScriptPickerOpen = false; advisorInstanceTargetChartId = ""; advisorPageTab = "library"; navigateToPage("advisors"); }}>Открыть библиотеку</button>
                  </div>
                {:else}
                  <div class="advisor-script-choice-list">
                    {#each advisorScripts as advisor (advisor.id)}
                      <div class="advisor-script-choice">
                        <div>
                          <strong>{advisor.name}</strong>
                          <span class="advisor-version-badge">{advisor.version}</span>
                        </div>
                        <button class="secondary-button advisor-instance-create-button" type="button" onclick={() => createAdvisorInstanceFromChart(advisor)}>Создать экземпляр</button>
                      </div>
                    {/each}
                  </div>
                {/if}
                {#if advisorLibraryError}<p class="inline-error" role="alert">{advisorLibraryError}</p>{/if}
                <div class="account-modal-actions">
                  <button class="secondary-button" type="button" onclick={() => { advisorScriptPickerOpen = false; advisorInstanceTargetChartId = ""; }}>Отмена</button>
                </div>
              </section>
            </div>
          {/if}
          {#if advisorAssignmentOpen}
            <div class="account-modal-backdrop" role="presentation" onclick={(event) => {
              if (event.target === event.currentTarget) advisorAssignmentOpen = false;
            }}>
              <section class="account-modal advisor-library-modal" role="dialog" aria-modal="true" aria-labelledby="advisor-assignment-title">
                <header class="account-modal-header">
                  <div>
                    <strong id="advisor-assignment-title">Советник для {selectedSymbol}</strong>
                    <span>Выберите настроенный экземпляр. На вкладке может быть назначен один советник.</span>
                  </div>
                  <button type="button" aria-label="Закрыть окно" onclick={() => (advisorAssignmentOpen = false)}>×</button>
                </header>
                {#if advisorLibraryLoading}
                  <p class="form-note">Загрузка библиотеки…</p>
                {:else if advisorInstances.length === 0}
                  <p class="form-note">На графике пока нет доступных экземпляров. Создайте новый из загруженной версии, чтобы назначить его на эту вкладку.</p>
                {:else}
                  <label class="filter-field advisor-library-select">
                    <span>Экземпляр советника</span>
                    <select bind:value={advisorSelectedId} disabled={activeAdvisorRun !== null}>
                      <option value="">Без советника</option>
                      {#each advisorInstances as instance (instance.id)}
                        <option value={instance.id}>{instance.name} · {instance.advisor_version}</option>
                      {/each}
                    </select>
                  </label>
                {/if}
                {#if advisorLibraryError}<p class="inline-error">{advisorLibraryError}</p>{/if}
                {#if activeAdvisorRun}<p class="form-note">Сначала остановите Auto и дождитесь подтверждения остановки, чтобы сменить назначение.</p>{/if}
                <div class="account-modal-note">Auto запускает выбранный экземпляр в изолированном контейнере на Demo Gateway или MT5 Demo. MT5 Real доступен только при включённом операторском разрешении, активном Risk Profile и явном подтверждении каждого запуска и перезапуска. Все заявки проходят серверный Risk Manager; Auto не отменяет ограничения Risk Profile.</div>
                <div class="account-modal-actions">
                  <button class="secondary-button" type="button" onclick={() => { advisorAssignmentOpen = false; void openAdvisorScriptPickerForChart(); }} disabled={activeAdvisorRun !== null}>Создать новый экземпляр</button>
                  <button class="secondary-button" type="button" onclick={() => (advisorAssignmentOpen = false)}>Отмена</button>
                  <button class="primary-button" type="button" onclick={() => assignAdvisorToActiveChart(advisorSelectedId)} disabled={advisorLibraryLoading || advisorInstances.length === 0 || activeAdvisorRun !== null}>Назначить</button>
                </div>
              </section>
            </div>
          {/if}
          {#if newOrderOpen}
            <button
              class="new-order-scrim"
              type="button"
              aria-label="Закрыть форму нового ордера"
              onclick={() => newOrderOpen = false}
            ></button>
          {/if}
          <aside
            class:open={newOrderOpen}
            class="new-order-drawer"
            aria-hidden={!newOrderOpen}
          >
            <div class="new-order-header">
              <div>
                <strong>New Order</strong>
                <span>{selectedSymbol}</span>
              </div>
              <button
                type="button"
                aria-label="Закрыть форму"
                onclick={() => newOrderOpen = false}
              >×</button>
            </div>
            <label class="filter-field new-order-field">
              <span>Тип исполнения</span>
              <select bind:value={newOrderType} onchange={handleNewOrderTypeChange}>
                <option value="market">Market Execution</option>
                <option value="buy_limit">Buy Limit</option>
                <option value="sell_limit">Sell Limit</option>
                <option value="buy_stop">Buy Stop</option>
                <option value="sell_stop">Sell Stop</option>
              </select>
            </label>
            {#if newOrderType !== "market"}
              <label class="filter-field new-order-field">
                <span>Цена ордера</span>
                <input
                  type="number"
                  inputmode="decimal"
                  min="0"
                  step={selectedInstrument?.tick_size ?? selectedInstrument?.point ?? "any"}
                  bind:value={newOrderPrice}
                />
              </label>
            {/if}
            <label class="filter-field new-order-field">
              <span>Volume</span>
              <input
                type="number"
                min={selectedInstrument?.min_volume ?? undefined}
                max={selectedInstrument?.max_volume ?? undefined}
                step={selectedInstrument?.volume_step ?? "any"}
                bind:value={tradeVolume}
              />
            </label>
            {#if selectedInstrument?.min_volume && selectedInstrument?.max_volume && selectedInstrument?.volume_step}
              <small class="new-order-hint">
                Min {selectedInstrument.min_volume} · Max {selectedInstrument.max_volume} · Step {selectedInstrument.volume_step}
              </small>
            {:else}
              <small class="new-order-hint">
                Ограничения объёма не получены от сервера. Проверка будет выполнена Risk Manager.
              </small>
            {/if}
            <div class="new-order-price-field">
              <label for="new-order-stop-loss">Stop Loss</label>
              <div class="new-order-stepper">
                <button type="button" aria-label="Уменьшить Stop Loss" onclick={() => adjustNewOrderPrice("sl", -1)}>−</button>
                <input
                  id="new-order-stop-loss"
                  type="number"
                  inputmode="decimal"
                  step={selectedInstrument?.tick_size ?? selectedInstrument?.point ?? "any"}
                  bind:value={tradeStopLoss}
                />
                <button type="button" aria-label="Увеличить Stop Loss" onclick={() => adjustNewOrderPrice("sl", 1)}>+</button>
              </div>
            </div>
            <div class="new-order-price-field">
              <label for="new-order-take-profit">Take Profit</label>
              <div class="new-order-stepper">
                <button type="button" aria-label="Уменьшить Take Profit" onclick={() => adjustNewOrderPrice("tp", -1)}>−</button>
                <input
                  id="new-order-take-profit"
                  type="number"
                  inputmode="decimal"
                  step={selectedInstrument?.tick_size ?? selectedInstrument?.point ?? "any"}
                  bind:value={tradeTakeProfit}
                />
                <button type="button" aria-label="Увеличить Take Profit" onclick={() => adjustNewOrderPrice("tp", 1)}>+</button>
              </div>
            </div>
            <label class="filter-field new-order-field">
              <span>Comment</span>
              <input type="text" maxlength="31" bind:value={newOrderComment} placeholder="Необязательно" />
            </label>
            {#if !riskProfile?.trading_enabled || riskProfile?.is_halted}
              <p class="new-order-warning">
                Торговля отключена или заблокирована профилем риска счёта.
              </p>
            {/if}
            {#if tradeError}<p class="inline-error new-order-feedback">{tradeError}</p>{/if}
            {#if tradeMessage}<p class="trade-message new-order-feedback">{tradeMessage}</p>{/if}
            {#if newOrderType === "market"}
              <div class="new-order-market-actions">
                <div>
                  <span>Bid · {selectedQuote?.bid ?? "—"}</span>
                  <button
                    class="trade-sell-button"
                    type="button"
                    disabled={newOrderDisabled}
                    onclick={() => submitNewOrder("sell")}
                  >SELL</button>
                </div>
                <div>
                  <span>Ask · {selectedQuote?.ask ?? "—"}</span>
                  <button
                    class="trade-buy-button"
                    type="button"
                    disabled={newOrderDisabled}
                    onclick={() => submitNewOrder("buy")}
                  >BUY</button>
                </div>
              </div>
            {:else}
              <button
                class="trade-buy-button new-order-place"
                type="button"
                disabled={newOrderDisabled}
                onclick={() => submitNewOrder()}
              >Place order</button>
            {/if}
          </aside>
          <article class="chart-card terminal-chart-card">
            {#if marketError}
              <div class="chart-empty inline-error">{marketError}</div>
            {:else if chartCandles.length === 0}
              <div class="chart-empty">Нет данных для выбранного инструмента и периода.</div>
            {:else}
              <div class="chart-layout">
                {#if chartOHLC}
                  <div class="chart-ohlc-values" aria-label="OHLC последней свечи">
                    <span><strong>O</strong> {chartOHLC.open}</span>
                    <span><strong>H</strong> {chartOHLC.high}</span>
                    <span><strong>L</strong> {chartOHLC.low}</span>
                    <span><strong>C</strong> {chartOHLC.close}</span>
                  </div>
                {/if}
                <div class="chart-scroll">
                  <svg class="candlestick-chart" style="width: 100%" viewBox="0 0 1000 300" preserveAspectRatio="none" role="img" aria-label={"График " + selectedSymbol + " " + timeframe}>
                    {#each chartPriceTicks as tick}
                      <line x1="12" x2="988" y1={tick.y} y2={tick.y} class="chart-grid" />
                    {/each}
                    {#each chartTimeTicks as tick}
                      <line x1={tick.x} x2={tick.x} y1={CHART_PLOT_TOP} y2={CHART_PLOT_BOTTOM} class="chart-time-grid" />
                    {/each}
                    {#if chartType === "candles"}
                      {#each chartCandles as candle (candle.time)}
                        <line x1={candle.x} x2={candle.x} y1={candle.highY} y2={candle.lowY} class={candle.bullish ? "candle-wick bullish" : "candle-wick bearish"} />
                        <rect x={candle.x - candle.width / 2} y={candle.bodyY} width={candle.width} height={candle.bodyHeight} rx="1" class={candle.bullish ? "candle-body bullish" : "candle-body bearish"} />
                      {/each}
                    {:else if chartType === "bars"}
                      {#each chartCandles as candle (candle.time)}
                        <line x1={candle.x} x2={candle.x} y1={candle.highY} y2={candle.lowY} class={candle.bullish ? "candle-wick bullish" : "candle-wick bearish"} />
                        <line x1={candle.x - candle.width * 0.45} x2={candle.x} y1={candle.bullish ? candle.bodyY + candle.bodyHeight : candle.bodyY} y2={candle.bullish ? candle.bodyY + candle.bodyHeight : candle.bodyY} class={candle.bullish ? "candle-wick bullish" : "candle-wick bearish"} />
                        <line x1={candle.x} x2={candle.x + candle.width * 0.45} y1={candle.bullish ? candle.bodyY : candle.bodyY + candle.bodyHeight} y2={candle.bullish ? candle.bodyY : candle.bodyY + candle.bodyHeight} class={candle.bullish ? "candle-wick bullish" : "candle-wick bearish"} />
                      {/each}
                    {:else}
                      <polyline points={chartLinePoints} class="chart-line" />
                    {/if}
                    {#if chartLivePriceY !== null}
                      <line
                        x1={CHART_PLOT_LEFT}
                        x2={CHART_PLOT_RIGHT}
                        y1={chartLivePriceY}
                        y2={chartLivePriceY}
                        class="chart-live-price-line"
                      />
                    {/if}
                    <line x1="12" x2="988" y1="252" y2="252" class="chart-axis-line" />
                    {#each chartTimeTicks as tick}
                      <line x1={tick.x} x2={tick.x} y1="252" y2="260" class="chart-axis-tick" />
                      <text
                        x={tick.x}
                        y="280"
                        text-anchor={tick.x < 45 ? "start" : tick.x > CHART_PLOT_RIGHT - 45 ? "end" : "middle"}
                        class={tick.kind === "date" ? "chart-time-label chart-date-label" : "chart-time-label"}
                      >{tick.label}</text>
                    {/each}
                  </svg>
                </div>
                <svg class="chart-price-scale" viewBox="0 0 76 300" preserveAspectRatio="none" role="img" aria-label="Ценовая шкала">
                  <line x1="0" x2="0" y1={CHART_PLOT_TOP} y2={CHART_PLOT_BOTTOM} class="chart-axis-line" />
                  {#each chartPriceTicks as tick}
                    <line x1="0" x2="6" y1={tick.y} y2={tick.y} class="chart-axis-tick" />
                    <text x="9" y={tick.y + 3} text-anchor="start" class="chart-price-label">{tick.label}</text>
                  {/each}
                  {#if chartLivePriceY !== null && chartLivePrice !== null}
                    <rect
                      x="7"
                      y={chartLivePriceY - 9}
                      width="68"
                      height="18"
                      rx="3"
                      class="chart-live-price-badge"
                    />
                    <text
                      x="10"
                      y={chartLivePriceY + 3}
                      text-anchor="start"
                      class="chart-live-price-label"
                    >{chartLivePrice.toFixed(chartPriceScale.digits)}</text>
                  {/if}
                </svg>
              </div>
            {/if}
          </article>
        </section>

        {#if showMarketWatch}
          <aside class="market-watch-panel">
            <div class="market-watch-symbol-search">
              <div class="market-watch-search-field">
                <input
                  type="search"
                  placeholder="Search symbol"
                  aria-label="Search symbol"
                  bind:value={symbolSearch}
                  onfocus={() => symbolSearchOpen = true}
                  onkeydown={(event) => { if (event.key === "Escape") symbolSearchOpen = false; }}
                />
                {#if symbolSearchOpen}
                  <button
                    class="market-watch-search-close"
                    type="button"
                    aria-label="Закрыть поиск"
                    title="Закрыть поиск"
                    onclick={() => symbolSearchOpen = false}
                  >×</button>
                {/if}
              </div>
              {#if symbolSearchOpen}
                <div class="market-watch-symbol-browser">
                  <div class="market-watch-search-toolbar">
                    <span>Инструменты брокера</span>
                  </div>
                  {#each groupedInstruments as group (group.path)}
                    <section class="market-watch-symbol-group">
                      <button
                        class="market-watch-group-toggle"
                        aria-expanded={!collapsedSymbolGroups[group.path]}
                        onclick={() => toggleSymbolGroup(group.path)}
                      >
                        <span>{collapsedSymbolGroups[group.path] ? "▸" : "▾"}</span>
                        <strong>{group.path}</strong>
                        <small>{group.instruments.length}</small>
                      </button>
                      {#if !collapsedSymbolGroups[group.path]}
                        {#each group.instruments as instrument (instrument.id)}
                          <div class="market-watch-search-row">
                            <button class="market-watch-search-symbol" onclick={() => selectSearchInstrument(instrument.symbol)}>
                              <strong>{instrument.symbol}</strong>
                              {#if instrument.canonical_symbol !== instrument.symbol}
                                <small>{instrument.canonical_symbol}</small>
                              {/if}
                            </button>
                            <button
                              class={activeSymbols.includes(instrument.symbol)
                                ? "market-watch-toggle active"
                                : "market-watch-toggle"}
                              disabled={marketPreferencesSaving}
                              aria-label={activeSymbols.includes(instrument.symbol) ? "Remove " + instrument.symbol : "Add " + instrument.symbol}
                              title={activeSymbols.includes(instrument.symbol) ? "Активный символ" : "Добавить в Market Watch"}
                              onclick={() => toggleActiveSymbol(instrument.symbol)}
                            >{activeSymbols.includes(instrument.symbol) ? "✓" : "+"}</button>
                          </div>
                        {/each}
                      {/if}
                    </section>
                  {:else}
                    <p class="market-watch-search-empty">Символы не найдены.</p>
                  {/each}
                </div>
              {/if}
            </div>
            <div class="market-watch-table-wrap">
              <table class="market-watch-table">
                <colgroup>
                  <col style="width: 30%" />
                  <col style="width: 24%" />
                  <col style="width: 24%" />
                  <col style="width: 22%" />
                </colgroup>
                <thead><tr><th>Symbol</th><th>Bid</th><th>Ask</th><th>Daily</th></tr></thead>
                <tbody>
                  {#each activeWatchRows as row (row.symbol)}
                    <tr class={row.symbol === selectedSymbol ? "active" : ""}>
                      <td><button class="market-symbol-button" onclick={() => selectSearchInstrument(row.symbol)}>{row.symbol}</button></td>
                      <td
                        class:market-watch-price-up={quoteDirectionsBySymbol[row.symbol]?.bid === "up"}
                        class:market-watch-price-down={quoteDirectionsBySymbol[row.symbol]?.bid === "down"}
                      >{row.quote?.bid ?? "—"}</td>
                      <td
                        class:market-watch-price-up={quoteDirectionsBySymbol[row.symbol]?.ask === "up"}
                        class:market-watch-price-down={quoteDirectionsBySymbol[row.symbol]?.ask === "down"}
                      >{row.quote?.ask ?? "—"}</td>
                      <td
                        class="daily-change"
                        class:market-watch-price-up={getDailyChangeDirection(row.quote?.daily_change ?? row.quote?.daily_change_percent) === "up"}
                        class:market-watch-price-down={getDailyChangeDirection(row.quote?.daily_change ?? row.quote?.daily_change_percent) === "down"}
                      >{row.quote?.daily_change ?? row.quote?.daily_change_percent ?? "—"}</td>
                    </tr>
                  {:else}
                    <tr><td colspan="4" class="table-empty">Нет активных символов</td></tr>
                  {/each}
                </tbody>
              </table>
            </div>
          </aside>
        {/if}
      </div>

      <section class="terminal-dock">
        <nav class="terminal-dock-tabs" aria-label="Панели терминала">
          <button class:active={activePanel === "trade"} onclick={() => setActivePanel("trade")}>Trade <span>{positions.filter((item) => item.status === "open").length}</span></button>
          <button class:active={activePanel === "history"} onclick={() => setActivePanel("history")}>History</button>
          <button class:active={activePanel === "journal"} onclick={() => setActivePanel("journal")}>Journal</button>
          <button class:active={activePanel === "advisor"} onclick={() => setActivePanel("advisor")}>Advisor</button>
          <button
            class="dock-market-toggle"
            onclick={toggleMarketWatchVisibility}
            disabled={marketWatchVisibilitySaving}
          >
            {marketWatchVisibilitySaving ? "Сохранение…" : showMarketWatch ? "Скрыть Market Watch" : "Показать Market Watch"}
          </button>
        </nav>
        <div class="terminal-dock-content">
          {#if activePanel === "trade"}
        {#if tradeMessage || tradeError}
          <div
            class="trade-feedback"
            class:trade-feedback-error={Boolean(tradeError)}
            role={tradeError ? "alert" : "status"}
          >
            {#if tradeMessage}<p class="trade-message">{tradeMessage}</p>{/if}
            {#if tradeError}<p class="inline-error">{tradeError}</p>{/if}
          </div>
        {/if}
        <div class="section-heading monitor-heading">
          <div>
            <h2>Открытые позиции <span class="count-badge">{filteredPositions.filter((item) => item.status === "open").length}</span></h2>
            <p>Позиции без подтверждения брокера остаются в списке до сверки</p>
            {#if positionsUpdatedAt}<p>Обновлено: {formatDateTime(positionsUpdatedAt)}</p>{/if}
            {#if positionsError}<p class="inline-error">Ошибка загрузки позиций: {positionsError}. Последние данные могут быть устаревшими.</p>{/if}
          </div>
        </div>
        <div class="quote-table-wrap">
          <table class="quote-table data-table">
            <thead>
              <tr><th class="numeric-cell">Ticket</th><th>Инструмент</th><th>Направление</th><th class="numeric-cell">Лот</th><th class="numeric-cell">Цена входа</th><th class="numeric-cell">Stop Loss</th><th class="numeric-cell">Take Profit</th><th>Прибыль</th><th>Открыта</th><th>Действие</th></tr>
            </thead>
            <tbody>
              {#each filteredPositions as position (position.id)}
                <tr class:position-unconfirmed={position.status === "unknown"}>
                  <td class="numeric-cell">{position.external_id}</td>
                  <td class="symbol-cell">{position.symbol}</td>
                  <td><span class={position.side === "buy" ? "direction buy" : "direction sell"}>{formatSide(position.side)}</span></td>
                  <td class="numeric-cell">{formatDecimal(position.volume)}</td>
                  <td class="numeric-cell">{formatDecimal(position.open_price)}</td>
                  <td class="numeric-cell">{formatDecimal(position.stop_loss)}</td>
                  <td class="numeric-cell">{formatDecimal(position.take_profit)}</td>
                  <td class={Number(position.profit) >= 0 ? "positive-value" : "negative-value"}>{formatMoney(position.profit, accounts.find((item) => item.id === selectedAccountId)?.currency)}</td>
                  <td>{formatDateTime(position.opened_at)}</td>
                  <td class="order-actions">
                    {#if position.status === "unknown"}
                      <span class="position-unconfirmed-badge">Ожидает сверки</span>
                    {:else}
                      <button
                        class="secondary-button"
                        onclick={() => beginPositionProtectionEdit(position)}
                        disabled={tradeSubmitting}
                      >
                        SL/TP
                      </button>
                      <button
                        class="close-position-button"
                        onclick={() => closePosition(position)}
                        disabled={tradeSubmitting}
                      >
                        Закрыть
                      </button>
                    {/if}
                  </td>
                </tr>
              {:else}
                <tr><td colspan="10" class="table-empty">Открытых позиций нет</td></tr>
              {/each}
            </tbody>
          </table>
        </div>

        {#if editingPositionId}
          <section class="trade-panel order-editor">
            <div class="trade-panel-header">
              <div>
                <strong>Защитные уровни позиции</strong>
                <span>Изменения проходят через Risk Manager и Demo Gateway</span>
              </div>
              <button
                class="secondary-button"
                onclick={() => editingPositionId = ""}
              >Закрыть</button>
            </div>
            <div class="trade-controls">
              <label class="filter-field">
                <span>Stop Loss</span>
                <input
                  type="text"
                  inputmode="decimal"
                  placeholder="Не задан"
                  bind:value={editingPositionStopLoss}
                />
              </label>
              <label class="filter-field">
                <span>Take Profit</span>
                <input
                  type="text"
                  inputmode="decimal"
                  placeholder="Не задан"
                  bind:value={editingPositionTakeProfit}
                />
              </label>
              <button
                class="primary-button"
                onclick={savePositionProtectionEdit}
                disabled={tradeSubmitting}
              >Сохранить</button>
            </div>
            {#if riskProfile?.is_halted || !riskProfile?.trading_enabled}
              <p class="halt-note">
                В режиме остановки разрешено только добавлять или усиливать защиту.
              </p>
            {/if}
          </section>
        {/if}

        {#if editingOrderId}
          <section class="trade-panel order-editor">
            <div class="trade-panel-header">
              <div>
                <strong>Изменение отложенной заявки</strong>
                <span>Изменения проверяются Risk Manager до передачи в Gateway</span>
              </div>
              <button class="secondary-button" onclick={() => editingOrderId = ""}>Закрыть</button>
            </div>
            <div class="trade-controls">
              <label class="filter-field">
                <span>Объём</span>
                <input type="text" inputmode="decimal" bind:value={editingOrderVolume} />
              </label>
              <label class="filter-field">
                <span>Цена</span>
                <input type="text" inputmode="decimal" bind:value={editingOrderPrice} />
              </label>
              <label class="filter-field">
                <span>Stop Loss</span>
                <input type="text" inputmode="decimal" placeholder="Не задан" bind:value={editingOrderStopLoss} />
              </label>
              <label class="filter-field">
                <span>Take Profit</span>
                <input type="text" inputmode="decimal" placeholder="Не задан" bind:value={editingOrderTakeProfit} />
              </label>
              <button class="primary-button" onclick={saveOrderEdit} disabled={tradeSubmitting || riskProfile?.is_halted}>
                Сохранить
              </button>
            </div>
          </section>
        {/if}

        <div class="section-heading monitor-heading">
          <div>
            <h2>Заявки <span class="count-badge">{filteredOrders.length}</span></h2>
            <p>Ожидающие исполнения и завершённые заявки</p>
          </div>
        </div>
        <div class="quote-table-wrap">
          <table class="quote-table data-table">
            <thead>
              <tr><th>Инструмент</th><th>Направление</th><th>Тип</th><th>Объём</th><th>Цена</th><th>Stop Loss</th><th>Take Profit</th><th>Статус</th><th>Создан</th><th>Действия</th></tr>
            </thead>
            <tbody>
              {#each filteredOrders as order (order.id)}
                <tr>
                  <td class="symbol-cell">{order.symbol}</td>
                  <td><span class={order.side === "buy" ? "direction buy" : "direction sell"}>{formatSide(order.side)}</span></td>
                  <td>{formatOrderType(order.order_type)}</td>
                  <td>{order.volume}</td>
                  <td>{order.price}</td>
                  <td>{order.stop_loss ?? "—"}</td>
                  <td>{order.take_profit ?? "—"}</td>
                  <td>
                    {formatStatus(order.status)}
                    {#if order.status === "rejected" && order.rejection_reason}
                      <small>{order.rejection_reason}</small>
                    {/if}
                  </td>
                  <td>{formatDateTime(order.created_at_broker)}</td>
                  <td class="order-actions">
                    {#if order.status === "pending"}
                      {#if accounts.find((item) => item.id === selectedAccountId)?.broker.adapter_key !== "mt5"}
                        <button
                          class="secondary-button"
                          onclick={() => beginOrderEdit(order)}
                          disabled={tradeSubmitting || riskProfile?.is_halted}
                        >Изменить</button>
                      {/if}
                      <button
                        class="danger-button"
                        onclick={() => cancelPendingOrder(order)}
                        disabled={tradeSubmitting}
                      >Отменить</button>
                    {:else}
                      —
                    {/if}
                  </td>
                </tr>
              {:else}
                <tr><td colspan="10" class="table-empty">Заявок нет</td></tr>
              {/each}
            </tbody>
          </table>
        </div>

        
          {:else if activePanel === "history"}
            <div class="terminal-history-filters">
              <div><strong>История операций</strong><span>Данные сделок выбранного счёта</span></div>
              <label class="filter-field"><span>С</span><input type="date" bind:value={startDate} /></label>
              <label class="filter-field"><span>По</span><input type="date" bind:value={endDate} /></label>
            </div>
            <div class="section-heading monitor-heading">
          <div>
            <h2>История сделок <span class="count-badge">{filteredDeals.length}</span></h2>
            <p>Исполненные сделки за выбранный период и инструмент</p>
          </div>
        </div>
        <div class="quote-table-wrap">
          <table class="quote-table data-table">
            <thead>
              <tr><th>Инструмент</th><th>Направление</th><th>Тип операции</th><th>Объём</th><th>Цена</th><th>Прибыль</th><th>Комиссия</th><th>Своп</th><th>Время исполнения</th></tr>
            </thead>
            <tbody>
              {#each filteredDeals as deal (deal.id)}
                <tr>
                  <td class="symbol-cell">{deal.symbol}</td>
                  <td><span class={deal.side === "buy" ? "direction buy" : "direction sell"}>{formatSide(deal.side)}</span></td>
                  <td>{formatEntryType(deal.entry_type)}</td>
                  <td>{deal.volume}</td>
                  <td>{deal.price}</td>
                  <td class={Number(deal.profit) >= 0 ? "positive-value" : "negative-value"}>{formatMoney(deal.profit, accounts.find((item) => item.id === selectedAccountId)?.currency)}</td>
                  <td>{formatMoney(deal.commission, accounts.find((item) => item.id === selectedAccountId)?.currency)}</td>
                  <td>{formatMoney(deal.swap, accounts.find((item) => item.id === selectedAccountId)?.currency)}</td>
                  <td>{formatDateTime(deal.executed_at)}</td>
                </tr>
              {:else}
                <tr><td colspan="9" class="table-empty">Сделок за выбранный период нет</td></tr>
              {/each}
            </tbody>
          </table>
        </div>
          {:else if activePanel === "journal"}
            <div class="terminal-journal-toolbar">
              <div class="terminal-history-filters">
                <div><strong>Журнал событий <span class="count-badge">{journalEvents.length}</span></strong><span>События выбранного торгового счёта</span></div>
                <label class="filter-field">
                  <span>Уровень</span>
                  <select bind:value={journalLevelFilter} onchange={() => void loadJournal(selectedAccountId)}>
                    <option value="">Все</option>
                    <option value="debug">Отладка</option>
                    <option value="info">Информация</option>
                    <option value="warning">Предупреждения</option>
                    <option value="error">Ошибки</option>
                    <option value="critical">Критические</option>
                  </select>
                </label>
                <label class="filter-field">
                  <span>Подсистема</span>
                  <select bind:value={journalSubsystemFilter} onchange={() => void loadJournal(selectedAccountId)}>
                    <option value="">Все</option>
                    <option value="system">Система</option>
                    <option value="network">Сеть</option>
                    <option value="trade">Торговля</option>
                    <option value="gateway">Шлюз</option>
                    <option value="advisor">Советник</option>
                  </select>
                </label>
                <label class="filter-field"><span>С</span><input type="date" bind:value={journalFromDate} onchange={() => void loadJournal(selectedAccountId)} /></label>
                <label class="filter-field"><span>По</span><input type="date" bind:value={journalToDate} onchange={() => void loadJournal(selectedAccountId)} /></label>
              </div>
            </div>
            {#if journalError}
              <p class="inline-error">{journalError}</p>
            {:else if journalLoading && journalEvents.length === 0}
              <div class="terminal-placeholder"><span class="terminal-spinner"></span><strong>Загрузка журнала…</strong></div>
            {:else}
              <div class="quote-table-wrap journal-table-wrap">
                <table class="quote-table data-table journal-table">
                  <thead>
                    <tr><th>Время</th><th>Уровень</th><th>Подсистема</th><th>Событие</th><th>Источник</th></tr>
                  </thead>
                  <tbody>
                    {#each journalEvents as event (event.id)}
                      <tr>
                        <td>{formatDateTime(event.occurred_at)}</td>
                        <td><span class={`journal-level journal-level-${event.level}`}>{journalLevelLabel(event.level)}</span></td>
                        <td>{journalSubsystemLabel(event.subsystem)}</td>
                        <td class="journal-event-cell">
                          <strong>{event.code}</strong>
                          <p>{event.message}</p>
                          {#if Object.keys(event.metadata).length > 0}
                            <details>
                              <summary>Детали</summary>
                              <pre>{JSON.stringify(event.metadata, null, 2)}</pre>
                            </details>
                          {/if}
                        </td>
                        <td>{event.source}</td>
                      </tr>
                    {:else}
                      <tr><td colspan="5" class="table-empty">Событий за выбранный период нет</td></tr>
                    {/each}
                  </tbody>
                </table>
              </div>
              {#if journalNext}
                <div class="journal-load-more">
                  <button
                    class="secondary-button"
                    onclick={() => void loadJournal(selectedAccountId, true)}
                    disabled={journalLoadingMore}
                  >{journalLoadingMore ? "Загрузка…" : "Загрузить ещё"}</button>
                </div>
              {/if}
            {/if}
          {:else}
            <section class="advisor-monitor-section">
              <div class="section-heading monitor-heading advisor-monitor-toolbar">
                <div>
                  <h2>Запуски Strategy Runner <span class="count-badge">{advisorRuns.length}</span></h2>
                  <p>Состояние всех запусков, независимо от выбранного торгового счёта</p>
                </div>
                <button
                  class="secondary-button"
                  type="button"
                  onclick={() => { void loadAdvisorRuns(); void loadAdvisorLogs(); }}
                  disabled={advisorRunBusy}
                >Обновить</button>
              </div>
              {#if advisorRunError}
                <p class="inline-error" role="alert">{advisorRunError}</p>
              {/if}
              <div class="quote-table-wrap">
                <table class="quote-table data-table advisor-run-table">
                  <thead>
                    <tr><th>Советник</th><th>Счёт / инструмент</th><th>Состояние</th><th>Heartbeat</th><th>Ошибка</th></tr>
                  </thead>
                  <tbody>
                    {#each advisorRuns as run (run.id)}
                      <tr>
                        <td>
                          <strong>{run.advisor_name}</strong>
                          <small>{run.name}</small>
                        </td>
                        <td>
                          <strong>{run.account_name} · {run.account_environment.toUpperCase()}</strong>
                          <small>{run.symbol} · {run.timeframe}</small>
                        </td>
                        <td>
                          <span class={`journal-level journal-level-${run.status === "running" ? "info" : run.status === "failed" ? "error" : run.status === "stopping" ? "warning" : "debug"}`}>
                            {run.status === "created" ? "Создан"
                              : run.status === "queued" ? "В очереди"
                              : run.status === "starting" ? "Запуск"
                              : run.status === "running" ? "Работает"
                              : run.status === "stopping" ? "Останавливается"
                              : run.status === "stopped" ? "Остановлен"
                              : "Ошибка"}
                          </span>
                          {#if run.lease_expires_at}
                            <small>Lease до {formatDateTime(run.lease_expires_at)}</small>
                          {/if}
                        </td>
                        <td>{run.heartbeat_at ? formatDateTime(run.heartbeat_at) : "—"}</td>
                        <td class="advisor-log-message">
                          {#if run.last_error_code}
                            <strong>{run.last_error_code}</strong>
                            <p>{run.last_error_message || "Подробности отсутствуют."}</p>
                          {:else}
                            —
                          {/if}
                        </td>
                      </tr>
                    {:else}
                      <tr><td colspan="5" class="table-empty">Запусков пока нет</td></tr>
                    {/each}
                  </tbody>
                </table>
              </div>
            </section>

            <section class="advisor-monitor-section">
              <div class="terminal-journal-toolbar">
                <div class="terminal-history-filters">
                  <div>
                    <strong>Журнал советников <span class="count-badge">{advisorLogs.length}</span></strong>
                    <span>Все экземпляры, независимо от выбранного счёта</span>
                  </div>
                  <label class="filter-field">
                    <span>Уровень</span>
                    <select
                      bind:value={advisorLogLevelFilter}
                      onchange={() => void loadAdvisorLogs()}
                    >
                      <option value="">Все</option>
                      <option value="debug">Отладка</option>
                      <option value="info">Информация</option>
                      <option value="warning">Предупреждения</option>
                      <option value="error">Ошибки</option>
                    </select>
                  </label>
                  <label class="filter-field">
                    <span>Экземпляр</span>
                    <select
                      bind:value={advisorLogInstanceFilter}
                      onchange={() => void loadAdvisorLogs()}
                    >
                      <option value="">Все экземпляры</option>
                      {#each advisorInstances as instance (instance.id)}
                        <option value={instance.id}>{instance.name}</option>
                      {/each}
                    </select>
                  </label>
                </div>
              </div>
              {#if advisorLogError}
                <p class="inline-error" role="alert">{advisorLogError}</p>
              {:else if advisorLogLoading && advisorLogs.length === 0}
                <div class="terminal-placeholder"><span class="terminal-spinner"></span><strong>Загрузка журнала советников…</strong></div>
              {:else}
                <div class="quote-table-wrap journal-table-wrap">
                  <table class="quote-table data-table journal-table advisor-log-table">
                    <thead>
                      <tr><th>Время</th><th>Советник / запуск</th><th>Уровень</th><th>Сообщение</th></tr>
                    </thead>
                    <tbody>
                      {#each advisorLogs as event (event.id)}
                        <tr>
                          <td>{formatDateTime(event.created_at)}</td>
                          <td>
                            <strong>{event.advisor_name}</strong>
                            <small>{event.run_name} · {event.symbol} · {event.timeframe} · gen {event.generation}</small>
                          </td>
                          <td>
                            <span class={`journal-level journal-level-${event.level === "error" ? "error" : event.level === "warning" ? "warning" : event.level === "info" ? "info" : "debug"}`}>
                              {event.level === "debug" ? "Отладка"
                                : event.level === "info" ? "Информация"
                                : event.level === "warning" ? "Предупреждение"
                                : "Ошибка"}
                            </span>
                          </td>
                          <td class="advisor-log-message">{event.message}</td>
                        </tr>
                      {:else}
                        <tr><td colspan="4" class="table-empty">Записей пока нет. SDK-журналы появятся после выполнения on_bar.</td></tr>
                      {/each}
                    </tbody>
                  </table>
                </div>
                {#if advisorLogNext}
                  <div class="journal-load-more">
                    <button
                      class="secondary-button"
                      type="button"
                      onclick={() => void loadAdvisorLogs(true)}
                      disabled={advisorLogLoadingMore}
                    >{advisorLogLoadingMore ? "Загрузка…" : "Загрузить ещё"}</button>
                  </div>
                {/if}
              {/if}
            </section>
          {/if}
        </div>
      </section>
    {/if}
  </main>

  {#if advisorInstanceDialogOpen}
    <div class="account-modal-backdrop" role="presentation" onclick={(event) => {
      if (event.target === event.currentTarget && !advisorInstanceSaving) {
        closeAdvisorInstanceDialog();
      }
    }}>
      <form
        class="account-modal advisor-instance-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="advisor-instance-title"
        onsubmit={(event) => {
          event.preventDefault();
          void saveAdvisorInstance();
        }}
      >
        <header class="account-modal-header">
          <div>
            <strong id="advisor-instance-title">
              {advisorInstanceEditId ? "Настройки экземпляра" : "Создать экземпляр"}
            </strong>
            <span>
              {selectedAdvisorInstanceScript?.name} · {selectedAdvisorInstanceScript?.version}
            </span>
          </div>
          <button
            type="button"
            aria-label="Закрыть окно"
            onclick={closeAdvisorInstanceDialog}
            disabled={advisorInstanceSaving}
          >×</button>
        </header>
        <label class="filter-field advisor-instance-name">
          <span>Имя экземпляра</span>
          <input bind:value={advisorInstanceName} maxlength="120" required />
        </label>
        <div class="advisor-parameter-list">
          <h3>Параметры советника</h3>
          {#each advisorInstanceSchemaEntries as [key, definition] (key)}
            <label class="filter-field advisor-parameter-field">
              <span>{definition.label ?? key}</span>
              {#if definition.type === "boolean"}
                <span class="advisor-boolean-control">
                  <input
                    type="checkbox"
                    checked={advisorInstanceParameters[key] === true}
                    onchange={(event) => updateAdvisorInstanceParameter(key, event)}
                  />
                  <span>{advisorInstanceParameters[key] === true ? "Включено" : "Выключено"}</span>
                </span>
              {:else if definition.type === "choice"}
                <select
                  value={String(advisorInstanceParameters[key] ?? definition.default)}
                  onchange={(event) => updateAdvisorInstanceParameter(key, event)}
                >
                  {#each definition.choices ?? [] as choice (choice)}
                    <option value={choice}>{choice}</option>
                  {/each}
                </select>
              {:else if definition.type === "string"}
                <input
                  type="text"
                  value={String(advisorInstanceParameters[key] ?? "")}
                  minlength={definition.min_length}
                  maxlength={definition.max_length}
                  oninput={(event) => updateAdvisorInstanceParameter(key, event)}
                />
              {:else}
                <input
                  type="number"
                  step={definition.step ?? (definition.type === "integer" ? 1 : "any")}
                  min={definition.minimum}
                  max={definition.maximum}
                  value={String(advisorInstanceParameters[key] ?? "")}
                  oninput={(event) => updateAdvisorInstanceParameter(key, event)}
                />
              {/if}
              {#if definition.description}
                <small class="advisor-parameter-description">{definition.description}</small>
              {/if}
            </label>
          {:else}
            <p class="form-note">У этого советника нет настраиваемых параметров.</p>
          {/each}
        </div>
        {#if advisorInstanceError}
          <p class="inline-error" role="alert">{advisorInstanceError}</p>
        {/if}
        <p class="account-modal-note">
          Экземпляр — конфигурация выбранной версии советника. Параметры сохраняются отдельно;
          Python-код не исполняется.
        </p>
        <div class="account-modal-actions">
          <button
            class="secondary-button"
            type="button"
            onclick={closeAdvisorInstanceDialog}
            disabled={advisorInstanceSaving}
          >Отмена</button>
          <button class="primary-button" type="submit" disabled={advisorInstanceSaving}>
            {advisorInstanceSaving ? "Сохранение…" : "Сохранить"}
          </button>
        </div>
      </form>
    </div>
  {/if}

  {#if advisorAddOpen}
    <div class="account-modal-backdrop" role="presentation" onclick={(event) => {
      if (event.target === event.currentTarget && !advisorLibrarySaving) advisorAddOpen = false;
    }}>
      <section class="account-modal advisor-library-modal" role="dialog" aria-modal="true" aria-labelledby="advisor-add-title">
        <header class="account-modal-header">
          <div>
            <strong id="advisor-add-title">Загрузить советник в библиотеку</strong>
            <span>Поддерживается формат MT Link Advisor SDK 0.1.</span>
          </div>
          <button type="button" aria-label="Закрыть окно" onclick={() => (advisorAddOpen = false)} disabled={advisorLibrarySaving}>×</button>
        </header>
        <div class="advisor-file-dropzone">
          <input
            bind:this={advisorFileInput}
            type="file"
            accept=".adv,text/plain"
            hidden
            onchange={uploadAdvisorSource}
            disabled={advisorLibrarySaving}
          />
          <span class="advisor-file-icon">⇧</span>
          <strong>Выберите файл советника</strong>
          <span>Формат .adv · UTF-8 · до 256 КиБ</span>
          <button
            class="secondary-button"
            type="button"
            onclick={() => advisorFileInput?.click()}
            disabled={advisorLibrarySaving}
          >{advisorLibrarySaving ? "Проверка и сохранение…" : "Выбрать файл"}</button>
        </div>
        <p class="account-modal-note">При добавлении проверяются SDK_VERSION, NAME, VERSION, PARAMETER_SCHEMA, класс Advisor и метод on_bar. Код сохраняется в PostgreSQL, но не исполняется.</p>
        {#if advisorLibraryError}<p class="inline-error" role="alert">{advisorLibraryError}</p>{/if}
        <div class="account-modal-actions">
          <button class="secondary-button" type="button" onclick={() => (advisorAddOpen = false)} disabled={advisorLibrarySaving}>Закрыть</button>
        </div>
      </section>
    </div>
  {/if}

  {#if showAccountSettings && activeAccount}
    <div class="account-modal-backdrop" role="presentation" onclick={(event) => {
      if (event.target === event.currentTarget) showAccountSettings = false;
    }}>
      <section class="account-modal" role="dialog" aria-modal="true" aria-labelledby="account-settings-title">
        <header class="account-modal-header">
          <div><strong id="account-settings-title">Настройки счёта</strong><span>{activeAccount.name}</span></div>
          <button type="button" aria-label="Закрыть настройки" onclick={() => (showAccountSettings = false)}>×</button>
        </header>
        <section class="account-modal-section">
          <h3>Торговый счёт</h3>
          <div class="account-settings-grid">
            <div><span>Брокер</span><strong>{activeAccount.broker.name}</strong></div>
            <div><span>Среда</span><strong>{activeAccount.environment.toUpperCase()}</strong></div>
            <div><span>Номер счёта</span><strong>{activeAccount.external_id || "—"}</strong></div>
            <div><span>Сервер</span><strong>{activeAccount.server || "—"}</strong></div>
            <div><span>Валюта</span><strong>{activeAccount.currency || "—"}</strong></div>
            <div><span>Плечо</span><strong>{activeAccount.leverage ? `1:${activeAccount.leverage}` : "—"}</strong></div>
            <div><span>Соединение</span><strong>{activeAccount.connection_status}</strong></div>
            <div><span>Пароль сохранён</span><strong>{activeAccount.credentials_configured ? "Да" : "Нет"}</strong></div>
          </div>
        </section>
        {#if riskProfile}
          <section class="account-modal-section">
            <h3>Параметры Risk Manager</h3>
            <div class="account-settings-grid">
              <div><span>Максимальный объём заявки</span><strong>{riskProfile.max_order_volume}</strong></div>
              <div><span>Максимум открытых позиций</span><strong>{riskProfile.max_open_positions}</strong></div>
              <div><span>Максимальный спред</span><strong>{riskProfile.max_spread_points} пунктов</strong></div>
              <div><span>Возраст котировки</span><strong>{riskProfile.max_quote_age_seconds} сек.</strong></div>
              <div><span>Разрешённые инструменты</span><strong>{riskProfile.allowed_symbols.length ? riskProfile.allowed_symbols.join(", ") : "Все активные инструменты"}</strong></div>
              <div><span>Дневной лимит убытка</span><strong>{Number(riskProfile.max_daily_loss) > 0 ? `${riskProfile.max_daily_loss} ${activeAccount.currency}` : "Отключён"}</strong></div>
              <div><span>Максимальная просадка</span><strong>{Number(riskProfile.max_drawdown_percent) > 0 ? `${riskProfile.max_drawdown_percent}%` : "Отключена"}</strong></div>
              <div><span>Обязательный Stop Loss</span><strong>{riskProfile.require_stop_loss ? "Да" : "Нет"}</strong></div>
              <div><span>Обязательный Take Profit</span><strong>{riskProfile.require_take_profit ? "Да" : "Нет"}</strong></div>
              <div><span>Разрешение на торговлю</span><strong>{riskProfile.trading_enabled ? "Включено" : "Отключено"}</strong></div>
              <div><span>Аварийная блокировка</span><strong>{riskProfile.is_halted ? "Включена" : "Нет"}</strong></div>
            </div>
          </section>
        {/if}
        <p class="account-modal-note">Параметры профиля риска доступны для просмотра. Изменение ограничений выполняется через администрирование платформы.</p>
        <div class="account-modal-actions"><button class="secondary-button" type="button" onclick={() => (showAccountSettings = false)}>Закрыть</button></div>
      </section>
    </div>
  {/if}

  {#if showDeleteAccountConfirm && activeAccount}
    <div class="account-modal-backdrop" role="presentation" onclick={(event) => {
      if (event.target === event.currentTarget && !deletingAccount) showDeleteAccountConfirm = false;
    }}>
      <section class="account-modal account-delete-modal" role="alertdialog" aria-modal="true" aria-labelledby="delete-account-title">
        <header class="account-modal-header">
          <div>
            <strong id="delete-account-title">Удалить торговый счёт?</strong>
            <span>{activeAccount.name} · {activeAccount.external_id || activeAccount.environment.toUpperCase()}</span>
          </div>
          <button type="button" aria-label="Закрыть предупреждение" onclick={() => (showDeleteAccountConfirm = false)} disabled={deletingAccount}>×</button>
        </header>
        <p>Счёт и связанные с ним данные будут удалены из MT Link. Восстановить их из интерфейса будет нельзя.</p>
        <p class="account-delete-warning">Важно: удаление не закрывает открытые позиции и не отменяет отложенные заявки у брокера. Проверьте состояние счёта непосредственно у брокера перед удалением.</p>
        {#if deleteAccountError}<p class="inline-error">{deleteAccountError}</p>{/if}
        <div class="account-modal-actions">
          <button class="secondary-button" type="button" onclick={() => (showDeleteAccountConfirm = false)} disabled={deletingAccount}>Отмена</button>
          <button class="danger-button" type="button" onclick={deleteSelectedAccount} disabled={deletingAccount}>{deletingAccount ? "Удаление…" : "Удалить счёт"}</button>
        </div>
      </section>
    </div>
  {/if}

  <footer class="terminal-footer">
    <span>MT Link · broker-neutral trading workspace</span>
    <span>{activeAccount ? activeAccount.broker.name + " / " + activeAccount.environment.toUpperCase() : "Счёт не выбран"} · Торговля контролируется серверным Risk Manager</span>
  </footer>
</div>
{/if}

