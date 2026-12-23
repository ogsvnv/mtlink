<script lang="ts">
  import { onMount } from "svelte";

  type ServiceStatus = "checking" | "online" | "error";
  type AccountStatus = "loading" | "ready" | "auth" | "error";

  type Broker = {
    id: string;
    slug: string;
    name: string;
    adapter_key: string;
    web_terminal_url: string;
    capabilities: Record<string, boolean>;
  };

  type Account = {
    id: string;
    name: string;
    environment: string;
    external_id: string;
    currency: string;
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
  };

  type Position = {
    id: string;
    external_id: string;
    symbol: string;
    side: string;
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

  type TradeRequestView = {
    id: string;
    operation: string;
    symbol: string | null;
    volume: string;
    status: string;
    risk_code: string;
    risk_message: string;
    created_at: string;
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

  let apiStatus = $state<ServiceStatus>("checking");
  let databaseStatus = $state<ServiceStatus>("checking");
  let gatewayStatus = $state<ServiceStatus>("checking");
  let accountStatus = $state<AccountStatus>("loading");
  let accounts = $state<Account[]>([]);
  let quotes = $state<Quote[]>([]);
  let positions = $state<Position[]>([]);
  let orders = $state<Order[]>([]);
  let deals = $state<Deal[]>([]);
  let bars = $state<Bar[]>([]);
  let riskProfile = $state<RiskProfile | null>(null);
  let tradeRequests = $state<TradeRequestView[]>([]);
  let tradeVolume = $state("0.10");
  let tradeStopLoss = $state("");
  let tradeTakeProfit = $state("");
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
  let startDate = $state(new Date().toISOString().slice(0, 10));
  let endDate = $state(new Date().toISOString().slice(0, 10));
  let quoteSource = $state("");
  let quoteUpdatedAt = $state("");
  let barsSource = $state("");
  let barsSynthetic = $state(false);
  let barsUpdatedAt = $state("");
  let creatingDemo = $state(false);
  let showMT5Form = $state(false);
  let creatingMT5 = $state(false);
  let connectingAccountId = $state("");
  let mt5WebTerminalUrl = $state("");
  let mt5Login = $state("");
  let mt5Password = $state("");
  let accountMessage = $state("");
  let monitorLoading = $state(false);
  let accountError = $state("");
  let marketError = $state("");

  const today = new Intl.DateTimeFormat("ru-RU", {
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(new Date());

  const navigation = [
    { label: "Обзор", active: true, icon: "◫" },
    { label: "Счета", active: false, icon: "▤" },
    { label: "Рынок", active: false, icon: "⌁" },
    { label: "Позиции", active: false, icon: "⇄" },
    { label: "Советники", active: false, icon: "⌘" },
    { label: "Риск-контроль", active: false, icon: "◇" },
  ];

  const filteredPositions = $derived(
    selectedSymbol ? positions.filter((item) => item.symbol === selectedSymbol) : positions,
  );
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

  const chartCandles = $derived.by((): CandleShape[] => {
    if (!bars.length) return [];

    const values = bars.flatMap((bar) => [
      Number(bar.high),
      Number(bar.low),
      Number(bar.open),
      Number(bar.close),
    ]);
    const minPrice = Math.min(...values);
    const maxPrice = Math.max(...values);
    const spread = maxPrice - minPrice || 1;
    const chartWidth = 968;
    const chartHeight = 220;
    const priceY = (value: string): number =>
      244 - ((Number(value) - minPrice) / spread) * chartHeight;
    const slotWidth = chartWidth / bars.length;

    return bars.map((bar, index) => {
      const openY = priceY(bar.open);
      const closeY = priceY(bar.close);
      return {
        time: bar.time,
        x: 16 + (index + 0.5) * slotWidth,
        highY: priceY(bar.high),
        lowY: priceY(bar.low),
        bodyY: Math.min(openY, closeY),
        bodyHeight: Math.max(2, Math.abs(openY - closeY)),
        width: Math.max(1, slotWidth * 0.62),
        bullish: Number(bar.close) >= Number(bar.open),
      };
    });
  });

  function getStatusClass(status: ServiceStatus): string {
    if (status === "online") return "online";
    if (status === "error") return "error";
    return "";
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

  function getRangeStart(): string {
    return new Date(`${startDate}T00:00:00.000Z`).toISOString();
  }

  function getRangeEnd(): string {
    const end = new Date(`${endDate}T00:00:00.000Z`);
    end.setUTCDate(end.getUTCDate() + 1);
    const now = new Date();
    return (end > now ? now : end).toISOString();
  }

  async function loadMarketBars(accountId: string): Promise<void> {
    marketError = "";
    if (!selectedSymbol) {
      bars = [];
      barsSource = "";
      return;
    }

    const query = new URLSearchParams({
      account_id: accountId,
      symbol: selectedSymbol,
      timeframe,
      from: getRangeStart(),
      to: getRangeEnd(),
      limit: "500",
    });

    try {
      const response = await fetch(`/api/v1/market/bars/?${query}`, {
        credentials: "same-origin",
      });
      const payload = await response.json();
      if (!response.ok) {
        throw new Error(payload.detail ?? Object.values(payload).flat().join(" "));
      }

      bars = payload.results as Bar[];
      barsSource = payload.source as string;
      barsSynthetic = Boolean(payload.synthetic);
      barsUpdatedAt = payload.updated_at as string;
    } catch (error) {
      bars = [];
      barsSource = "";
      marketError = error instanceof Error
        ? error.message
        : "Не удалось загрузить исторические свечи.";
    }
  }

  async function loadAccountData(accountId: string): Promise<void> {
    if (!accountId) return;
    selectedAccountId = accountId;
    monitorLoading = true;
    accountError = "";
    marketError = "";

    try {
      const endpoints = ["quotes", "positions", "orders", "deals"];
      const [responses, riskResponse, tradeResponse] = await Promise.all([
        Promise.all(
          endpoints.map((endpoint) =>
            fetch(`/api/v1/accounts/${accountId}/${endpoint}/`, {
              credentials: "same-origin",
            }),
          ),
        ),
        fetch(`/api/v1/accounts/${accountId}/risk/`, {
          credentials: "same-origin",
        }),
        fetch(`/api/v1/accounts/${accountId}/trade-requests/`, {
          credentials: "same-origin",
        }),
      ]);

      if (
        responses.some((response) => !response.ok)
        || !riskResponse.ok
        || !tradeResponse.ok
      ) {
        throw new Error("Не удалось загрузить данные торгового счёта.");
      }

      const [quotePayload, positionPayload, orderPayload, dealPayload] = await Promise.all(
        responses.map((response) => response.json()),
      ) as [
        ListPayload<Quote>,
        ListPayload<Position>,
        ListPayload<Order>,
        ListPayload<Deal>,
      ];
      const riskPayload = await riskResponse.json() as RiskProfile;
      const tradePayload = await tradeResponse.json() as TradeRequestView[];

      quotes = quotePayload.results;
      positions = positionPayload.results;
      orders = orderPayload.results;
      deals = dealPayload.results;
      riskProfile = riskPayload;
      tradeRequests = tradePayload.slice(0, 10);
      quoteSource = quotePayload.source;
      quoteUpdatedAt = quotePayload.updated_at;

      if (!quotes.some((quote) => quote.symbol === selectedSymbol)) {
        selectedSymbol = quotes[0]?.symbol ?? "";
      }
      gatewayStatus = "online";
      await loadMarketBars(accountId);
    } catch (error) {
      quotes = [];
      positions = [];
      orders = [];
      deals = [];
      bars = [];
      riskProfile = null;
      tradeRequests = [];
      quoteSource = "";
      quoteUpdatedAt = "";
      barsSource = "";
      barsUpdatedAt = "";
      accountError = error instanceof Error
        ? error.message
        : "Ошибка загрузки данных счёта.";
      gatewayStatus = "error";
    } finally {
      monitorLoading = false;
    }
  }

  async function loadAccounts(): Promise<void> {
    accountStatus = "loading";
    accountError = "";

    try {
      const response = await fetch("/api/v1/accounts/", {
        credentials: "same-origin",
      });

      if (response.status === 401 || response.status === 403) {
        accountStatus = "auth";
        gatewayStatus = "checking";
        accounts = [];
        quotes = [];
        positions = [];
        orders = [];
        deals = [];
        bars = [];
        riskProfile = null;
        tradeRequests = [];
        selectedAccountId = "";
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
        riskProfile = null;
        tradeRequests = [];
        selectedAccountId = "";
      }
    } catch (error) {
      accountStatus = "error";
      gatewayStatus = "error";
      accountError = error instanceof Error ? error.message : "Ошибка загрузки счетов.";
    }
  }

  function handleAccountChange(event: Event): void {
    const accountId = (event.currentTarget as HTMLSelectElement).value;
    tradeMessage = "";
    tradeError = "";
    tradePendingKey = "";
    tradePendingFingerprint = "";
    void loadAccountData(accountId);
  }

  async function applyMarketFilters(): Promise<void> {
    await loadMarketBars(selectedAccountId);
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
        tradeError = "Брокер не подтвердил результат. Обновите позиции и историю сделок; не отправляйте эту команду повторно.";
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
                  : result.status === "filled"
                    ? (isDemo ? "Демо-операция исполнена." : "Торговая операция исполнена брокером.")
                    : result.status === "partially_filled"
                      ? "Часть позиции закрыта."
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

    tradeError = "";
    tradeMessage = "";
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
      tradeMessage = enabled
        ? "Торговля разрешена для этого счёта."
        : "Отправка новых торговых команд отключена.";
      await loadAccountData(selectedAccountId);
    } catch (error) {
      tradeError = error instanceof Error
        ? error.message
        : "Не удалось изменить доступ к торговле.";
    }
  }

  async function toggleTradingHalt(): Promise<void> {
    if (!riskProfile) return;
    tradeError = "";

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
      tradeMessage = riskProfile.is_halted
        ? "Новые входы заблокированы. Закрытие позиций остаётся доступным."
        : "Аварийная блокировка снята.";
      await loadAccountData(selectedAccountId);
    } catch (error) {
      tradeError = error instanceof Error
        ? error.message
        : "Не удалось изменить состояние Risk Manager.";
    }
  }

  function openMT5Form(): void {
    showMT5Form = !showMT5Form;
    accountError = "";
    accountMessage = "";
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
        accountStatus = "auth";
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
          web_terminal_url: mt5WebTerminalUrl.trim(),
          credentials: {
            login: mt5Login.trim(),
            password: mt5Password,
          },
        }),
      });
      const payload = await response.json() as Record<string, unknown>;
      if (response.status === 401 || response.status === 403) {
        accountStatus = "auth";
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
      mt5WebTerminalUrl = "";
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
        accountStatus = "auth";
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

  onMount(async () => {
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

    await loadAccounts();
  });
</script>

<svelte:head>
  <title>MT Link — торговая платформа</title>
  <meta
    name="description"
    content="MT Link — платформа управления торговыми счетами и Python-стратегиями."
  />
</svelte:head>

<div class="app-shell">
  <aside class="sidebar">
    <a class="brand" href="/" aria-label="MT Link — главная">
      <span class="brand-mark">M</span>
      <span class="brand-copy">
        <strong>MT Link</strong>
        <small>TRADING PLATFORM</small>
      </span>
    </a>

    <div class="workspace-label">РАБОЧЕЕ ПРОСТРАНСТВО</div>
    <nav aria-label="Основная навигация">
      {#each navigation as item}
        <div class={item.active ? "nav-item active" : "nav-item"}>
          <span class="nav-icon">{item.icon}</span>
          <span>{item.label}</span>
          {#if item.label !== "Обзор"}
            <span class="nav-soon">скоро</span>
          {/if}
        </div>
      {/each}
    </nav>

    <div class="sidebar-bottom">
      <div class="environment">
        <span class="environment-dot"></span>
        <span>PLATFORM CORE</span>
      </div>
      <div class="sidebar-version">MT Link · 0.3.0</div>
    </div>
  </aside>

  <main class="main-content">
    <header class="topbar">
      <div class="breadcrumbs">Рабочее пространство <span>/</span> Обзор</div>
      <div class="topbar-right">
        <span class="mode-badge">DEMO GATEWAY</span>
        <a class="avatar" href="/admin/login/?next=/" aria-label="Вход в платформу">U</a>
      </div>
    </header>

    <section class="page">
      <div class="page-heading">
        <div>
          <div class="eyebrow">ПАНЕЛЬ УПРАВЛЕНИЯ</div>
          <h1>Обзор платформы</h1>
          <p>Состояние MT Link и мониторинг торговых счетов.</p>
        </div>
        <div class="date-label">{today}</div>
      </div>

      <section class="welcome-card">
        <div class="welcome-copy">
          <span class="welcome-label">MT LINK CORE</span>
          <h2>Единая платформа для торговых счетов и стратегий.</h2>
          <p>
            Ядро MT Link работает независимо от брокеров. Demo Gateway предоставляет
            демонстрационные данные без подключения к реальным торговым серверам.
          </p>
        </div>
        <div class="welcome-symbol" aria-hidden="true">
          <div class="symbol-ring ring-one"></div>
          <div class="symbol-ring ring-two"></div>
          <div class="symbol-core">M</div>
        </div>
      </section>

      <div class="section-heading">
        <div>
          <h2>Состояние системы</h2>
          <p>Статус сервисов и доступность шлюза</p>
        </div>
      </div>

      <div class="status-grid">
        <article class="status-card">
          <div class="status-card-top">
            <span class="status-icon api-icon">API</span>
            <span class={`status-pill ${getStatusClass(apiStatus)}`}>
              {apiStatus === "online" ? "Работает" : apiStatus === "error" ? "Недоступен" : "Проверка"}
            </span>
          </div>
          <h3>Backend API</h3>
          <p>Django REST Framework</p>
        </article>

        <article class="status-card">
          <div class="status-card-top">
            <span class="status-icon db-icon">DB</span>
            <span class={`status-pill ${getStatusClass(databaseStatus)}`}>
              {databaseStatus === "online" ? "Работает" : databaseStatus === "error" ? "Недоступна" : "Проверка"}
            </span>
          </div>
          <h3>База данных</h3>
          <p>PostgreSQL</p>
        </article>

        <article class="status-card">
          <div class="status-card-top">
            <span class="status-icon gateway-icon">GW</span>
            <span class={`status-pill ${getStatusClass(gatewayStatus)}`}>
              {gatewayStatus === "online" ? "Доступен" : gatewayStatus === "error" ? "Ошибка" : accountStatus === "ready" ? "Нет счёта" : "Требуется вход"}
            </span>
          </div>
          <h3>Demo Gateway</h3>
          <p>Broker-neutral read-only adapter</p>
        </article>
      </div>

      <div class="section-heading account-heading">
        <div>
          <h2>Торговые счета</h2>
          <p>Баланс и данные загружаются через Gateway API</p>
        </div>
        <div class="button-row">
          <button class="secondary-button" onclick={openMT5Form} disabled={creatingMT5}>
            {showMT5Form ? "Закрыть форму" : "Подключить MT5"}
          </button>
          {#if accounts.length > 0}
            <button class="secondary-button" onclick={createDemoAccount} disabled={creatingDemo}>
              {creatingDemo ? "Обновление…" : "Обновить демо-данные"}
            </button>
          {/if}
          <button class="primary-button" onclick={createDemoAccount} disabled={creatingDemo}>
            {creatingDemo ? "Создание…" : "Добавить демо-счёт"}
          </button>
        </div>
      </div>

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
              <p>Укажите адрес веб-терминала брокера и данные торгового счёта.</p>
            </div>
          </div>
          <div class="mt5-form-grid">
            <label class="filter-field mt5-server-field">
              <span>Адрес веб-терминала</span>
              <input
                bind:value={mt5WebTerminalUrl}
                type="url"
                maxlength="500"
                autocomplete="url"
                placeholder="https://gerchik.co/ru/mt5web"
                required
              />
            </label>
            <label class="filter-field">
              <span>Логин счёта MT5</span>
              <input bind:value={mt5Login} inputmode="numeric" pattern="[0-9]+" maxlength="20" autocomplete="username" required />
            </label>
            <label class="filter-field">
              <span>Пароль основного счёта MT5</span>
              <input bind:value={mt5Password} type="password" maxlength="256" autocomplete="new-password" required />
            </label>
          </div>
          <p class="form-note">Используется основной пароль MT5 с торговыми полномочиями. Адрес веб-терминала помогает определить брокера и торговый сервер; соединение устанавливается напрямую с MT5. Пароль шифруется сервером и не отображается повторно. Торговля включается отдельно после проверки соединения.</p>
          <div class="button-row mt5-actions">
            <button class="primary-button" type="submit" disabled={creatingMT5 || !mt5Password || !mt5Login.trim() || !mt5WebTerminalUrl.trim()}>
              {creatingMT5 ? "Подключение…" : "Сохранить и проверить"}
            </button>
            <button class="secondary-button" type="button" onclick={() => (showMT5Form = false)} disabled={creatingMT5}>
              Отмена
            </button>
          </div>
        </form>
      {/if}

      {#if accountMessage}
        <p class="inline-success">{accountMessage}</p>
      {/if}
      {#if accountError}
        <p class="inline-error">{accountError}</p>
      {/if}

      {#if accountStatus === "loading"}
        <div class="empty-state">Загрузка счетов…</div>
      {:else if accountStatus === "auth"}
        <div class="empty-state auth-state">
          <strong>Требуется авторизация</strong>
          <p>Войдите через панель Django, чтобы просматривать свои счета и создавать демо-счёт.</p>
          <a class="primary-button link-button" href="/admin/login/?next=/">Войти в MT Link</a>
        </div>
      {:else if accountStatus === "error"}
        <div class="empty-state error-state">{accountError}</div>
      {:else if accounts.length === 0}
        <div class="empty-state">
          <strong>Демо-счётов пока нет</strong>
          <p>Создайте персональный демонстрационный счёт с котировками, позициями и историей.</p>
        </div>
      {:else}
        <div class="account-toolbar">
          <label class="filter-field">
            <span>Торговый счёт</span>
            <select bind:value={selectedAccountId} onchange={handleAccountChange}>
              {#each accounts as account (account.id)}
                <option value={account.id}>{account.name} · {account.broker.name}</option>
              {/each}
            </select>
          </label>
        </div>

        {#each accounts.filter((account) => account.id === selectedAccountId) as account (account.id)}
          <article class="account-card">
            <div class="account-card-header">
              <div>
                <span class="account-broker">{account.broker.name} · {account.environment.toUpperCase()}</span>
                <h3>{account.name}</h3>
                <span class="account-id">{account.external_id}</span>
              </div>
              <div class="account-actions">
                <span class={account.connection_status === "connected" ? "connection-badge connected" : "connection-badge"}>
                  {account.connection_status === "connected" ? "Подключён" : account.connection_status}
                </span>
                {#if account.broker.slug === "alfa-forex" && account.credentials_configured && account.connection_status !== "connected"}
                  <button
                    class="secondary-button"
                    onclick={() => testMT5Connection(account.id)}
                    disabled={connectingAccountId === account.id}
                  >
                    {connectingAccountId === account.id ? "Проверка…" : "Проверить соединение"}
                  </button>
                {/if}
              </div>
            </div>
            <div class="account-metrics">
              <div><span>Баланс</span><strong>{formatMoney(account.snapshot?.balance, account.currency || "USD")}</strong></div>
              <div><span>Equity</span><strong>{formatMoney(account.snapshot?.equity, account.currency || "USD")}</strong></div>
              <div><span>Маржа</span><strong>{formatMoney(account.snapshot?.margin, account.currency || "USD")}</strong></div>
              <div><span>Свободная маржа</span><strong>{formatMoney(account.snapshot?.free_margin, account.currency || "USD")}</strong></div>
              <div><span>Открытые позиции</span><strong>{positions.length}</strong></div>
            </div>
            <div class="data-source">
              Источник snapshot: {account.snapshot?.source ?? "—"}
              <span>Обновлено: {formatDateTime(account.snapshot?.observed_at)}</span>
            </div>
          </article>
        {/each}

        {#if accountError}
          <p class="inline-error">{accountError}</p>
        {/if}

        <div class="section-heading quote-heading">
          <div>
            <h2>Котировки</h2>
            <p>{quoteSource || "Gateway"} · {formatDateTime(quoteUpdatedAt)}</p>
          </div>
        </div>
        <div class="quote-table-wrap">
          <table class="quote-table data-table">
            <thead><tr><th>Инструмент</th><th>Bid</th><th>Ask</th><th>Спред</th><th>Время</th></tr></thead>
            <tbody>
              {#each quotes as quote (quote.id)}
                <tr>
                  <td class="symbol-cell">{quote.symbol}</td>
                  <td>{quote.bid}</td>
                  <td>{quote.ask}</td>
                  <td>{(Number(quote.ask) - Number(quote.bid)).toFixed(5)}</td>
                  <td>{formatDateTime(quote.observed_at)}</td>
                </tr>
              {:else}
                <tr><td colspan="5" class="table-empty">Нет котировок</td></tr>
              {/each}
            </tbody>
          </table>
        </div>

        <div class="section-heading monitor-heading">
          <div>
            <h2>Торговля</h2>
            <p>Торговые команды проходят серверный Risk Manager перед отправкой в подключённый шлюз</p>
          </div>
          {#if riskProfile}
            <span class={riskProfile.is_halted ? "halt-badge halted" : "halt-badge"}>
              {riskProfile.is_halted
                ? "ВХОДЫ ОСТАНОВЛЕНЫ"
                : riskProfile.trading_enabled
                  ? "РИСК-КОНТРОЛЬ АКТИВЕН"
                  : "ТОРГОВЛЯ ОТКЛЮЧЕНА"}
            </span>
          {/if}
        </div>

        {#if riskProfile}
          <section class="trade-panel">
            <div class="trade-panel-header">
              <div>
                <strong>Параметры риска</strong>
                <span>
                  Максимальный объём {riskProfile.max_order_volume} ·
                  До {riskProfile.max_open_positions} позиций ·
                  Спред до {riskProfile.max_spread_points} пунктов
                </span>
                <span>
                  Дневной убыток: {Number(riskProfile.max_daily_loss) > 0
                    ? riskProfile.max_daily_loss
                    : "выкл."} ·
                  Просадка: {Number(riskProfile.max_drawdown_percent) > 0
                    ? `${riskProfile.max_drawdown_percent}%`
                    : "выкл."} ·
                  SL: {riskProfile.require_stop_loss ? "обязателен" : "не требуется"} ·
                  TP: {riskProfile.require_take_profit ? "обязателен" : "не требуется"}
                </span>
              </div>
              <div class="button-row">
                <button
                  class={riskProfile.trading_enabled ? "secondary-button" : "primary-button"}
                  onclick={toggleAccountTrading}
                  disabled={tradeSubmitting}
                >
                  {riskProfile.trading_enabled ? "Отключить торговлю" : "Разрешить торговлю"}
                </button>
                <button
                  class={riskProfile.is_halted ? "secondary-button" : "danger-button"}
                  onclick={toggleTradingHalt}
                  disabled={tradeSubmitting}
                >
                  {riskProfile.is_halted ? "Возобновить входы" : "Аварийная остановка"}
                </button>
              </div>
            </div>
            <div class="trade-controls">
              <label class="filter-field">
                <span>Инструмент</span>
                <select bind:value={selectedSymbol}>
                  {#each quotes as quote (quote.id)}
                    <option value={quote.symbol}>{quote.symbol}</option>
                  {/each}
                </select>
              </label>
              <label class="filter-field">
                <span>Объём</span>
                <input type="number" min="0.01" step="0.01" bind:value={tradeVolume} />
              </label>
              <label class="filter-field">
                <span>
                  {riskProfile.require_stop_loss
                    ? "Stop Loss · обязательно"
                    : "Stop Loss · опционально"}
                </span>
                <input
                  type="text"
                  inputmode="decimal"
                  placeholder="Не задан"
                  bind:value={tradeStopLoss}
                />
              </label>
              <label class="filter-field">
                <span>
                  {riskProfile.require_take_profit
                    ? "Take Profit · обязательно"
                    : "Take Profit · опционально"}
                </span>
                <input
                  type="text"
                  inputmode="decimal"
                  placeholder="Не задан"
                  bind:value={tradeTakeProfit}
                />
              </label>
              <button
                class="trade-buy-button"
                onclick={() => submitMarketTrade("market_buy")}
                disabled={tradeSubmitting || riskProfile.is_halted || !riskProfile.trading_enabled || !selectedSymbol}
              >
                BUY · Купить
              </button>
              <button
                class="trade-sell-button"
                onclick={() => submitMarketTrade("market_sell")}
                disabled={tradeSubmitting || riskProfile.is_halted || !riskProfile.trading_enabled || !selectedSymbol}
              >
                SELL · Продать
              </button>
            </div>
            <div class="trade-controls pending-order-controls">
              <label class="filter-field">
                <span>Отложенная заявка</span>
                <select bind:value={pendingSide}>
                  <option value="buy">BUY</option>
                  <option value="sell">SELL</option>
                </select>
              </label>
              <label class="filter-field">
                <span>Тип</span>
                <select bind:value={pendingOrderType}>
                  <option value="limit">LIMIT</option>
                  <option value="stop">STOP</option>
                </select>
              </label>
              <label class="filter-field">
                <span>Цена заявки</span>
                <input type="text" inputmode="decimal" placeholder="1.08000" bind:value={pendingOrderPrice} />
              </label>
              <button
                class="secondary-button"
                onclick={submitPendingOrder}
                disabled={tradeSubmitting || riskProfile.is_halted || !riskProfile.trading_enabled || !selectedSymbol}
              >
                Разместить ордер
              </button>
            </div>
            {#if tradeMessage}
              <p class="trade-message">{tradeMessage}</p>
            {/if}
            {#if tradeError}
              <p class="inline-error">{tradeError}</p>
            {/if}
            {#if riskProfile.is_halted}
              <p class="halt-note">Аварийная остановка запрещает новые позиции, но не мешает закрывать открытые.</p>
            {/if}
          </section>

          {#if tradeRequests.length > 0}
            <div class="section-heading compact-heading">
              <div>
                <h2>Последние команды</h2>
                <p>Результаты Risk Manager и Demo Gateway</p>
              </div>
            </div>
            <div class="quote-table-wrap">
              <table class="quote-table data-table">
                <thead>
                  <tr><th>Операция</th><th>Инструмент</th><th>Объём</th><th>Статус</th><th>Результат проверки</th><th>Время</th></tr>
                </thead>
                <tbody>
                  {#each tradeRequests as tradeRequest (tradeRequest.id)}
                    <tr>
                      <td>{tradeRequest.operation}</td>
                      <td>{tradeRequest.symbol ?? "—"}</td>
                      <td>{tradeRequest.volume}</td>
                      <td>{tradeRequest.status}</td>
                      <td>{tradeRequest.risk_message || tradeRequest.risk_code}</td>
                      <td>{formatDateTime(tradeRequest.created_at)}</td>
                    </tr>
                  {/each}
                </tbody>
              </table>
            </div>
          {/if}
        {/if}

        <div class="section-heading monitor-heading">
          <div>
            <h2>Рыночная история</h2>
            <p>Исторические OHLC-свечи и фильтры торговых данных</p>
          </div>
        </div>

        <div class="filter-panel">
          <label class="filter-field">
            <span>Инструмент</span>
            <select bind:value={selectedSymbol}>
              {#each quotes as quote (quote.id)}
                <option value={quote.symbol}>{quote.symbol}</option>
              {/each}
            </select>
          </label>
          <label class="filter-field">
            <span>Таймфрейм</span>
            <select bind:value={timeframe}>
              <option value="M1">M1</option>
              <option value="M5">M5</option>
              <option value="M15">M15</option>
              <option value="M30">M30</option>
              <option value="H1">H1</option>
              <option value="H4">H4</option>
              <option value="D1">D1</option>
            </select>
          </label>
          <label class="filter-field">
            <span>С</span>
            <input type="date" bind:value={startDate} />
          </label>
          <label class="filter-field">
            <span>По</span>
            <input type="date" bind:value={endDate} />
          </label>
          <button class="primary-button filter-submit" onclick={applyMarketFilters} disabled={monitorLoading || !selectedSymbol}>
            Показать
          </button>
        </div>

        <article class="chart-card">
          <div class="chart-header">
            <div>
              <strong>{selectedSymbol || "—"} · {timeframe}</strong>
              <span>{barsSource || "Исторические данные"} · {formatDateTime(barsUpdatedAt)}</span>
            </div>
            {#if barsSynthetic}
              <span class="synthetic-badge">СИНТЕТИЧЕСКИЕ ДАННЫЕ</span>
            {/if}
          </div>
          {#if marketError}
            <div class="chart-empty inline-error">{marketError}</div>
          {:else if bars.length === 0}
            <div class="chart-empty">Нет свечей для выбранных параметров.</div>
          {:else}
            <div class="chart-scroll">
              <svg class="candlestick-chart" viewBox="0 0 1000 270" role="img" aria-label="График свечей {selectedSymbol} {timeframe}">
                {#each [0, 1, 2, 3, 4] as line}
                  <line x1="12" x2="988" y1={18 + line * 55} y2={18 + line * 55} class="chart-grid" />
                {/each}
                {#each chartCandles as candle (candle.time)}
                  <line
                    x1={candle.x}
                    x2={candle.x}
                    y1={candle.highY}
                    y2={candle.lowY}
                    class={candle.bullish ? "candle-wick bullish" : "candle-wick bearish"}
                  />
                  <rect
                    x={candle.x - candle.width / 2}
                    y={candle.bodyY}
                    width={candle.width}
                    height={candle.bodyHeight}
                    rx="1"
                    class={candle.bullish ? "candle-body bullish" : "candle-body bearish"}
                  />
                {/each}
              </svg>
            </div>
            <div class="chart-legend">
              <span>Свечей: {bars.length}</span>
              <span>Последняя: {formatDateTime(bars[bars.length - 1].time)}</span>
              <span>Объём — условные единицы</span>
            </div>
          {/if}
        </article>

        <div class="section-heading monitor-heading">
          <div>
            <h2>Открытые позиции <span class="count-badge">{filteredPositions.length}</span></h2>
            <p>Позиции, открытые на выбранном счёте</p>
          </div>
        </div>
        <div class="quote-table-wrap">
          <table class="quote-table data-table">
            <thead>
              <tr><th>Инструмент</th><th>Направление</th><th>Объём</th><th>Цена входа</th><th>Stop Loss</th><th>Take Profit</th><th>Прибыль</th><th>Открыта</th><th>Действие</th></tr>
            </thead>
            <tbody>
              {#each filteredPositions as position (position.id)}
                <tr>
                  <td class="symbol-cell">{position.symbol}</td>
                  <td><span class={position.side === "buy" ? "direction buy" : "direction sell"}>{formatSide(position.side)}</span></td>
                  <td>{position.volume}</td>
                  <td>{position.open_price}</td>
                  <td>{position.stop_loss ?? "—"}</td>
                  <td>{position.take_profit ?? "—"}</td>
                  <td class={Number(position.profit) >= 0 ? "positive-value" : "negative-value"}>{formatMoney(position.profit, accounts.find((item) => item.id === selectedAccountId)?.currency)}</td>
                  <td>{formatDateTime(position.opened_at)}</td>
                  <td class="order-actions">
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
                  </td>
                </tr>
              {:else}
                <tr><td colspan="9" class="table-empty">Открытых позиций нет</td></tr>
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
      {/if}

      <div class="section-heading roadmap-heading">
        <div>
          <h2>Ближайшие этапы</h2>
          <p>Последовательность создания платформы</p>
        </div>
        <a href="https://github.com/ogsvnv/mtlink/blob/main/docs/ROADMAP.md" target="_blank" rel="noreferrer">
          Вся дорожная карта <span>↗</span>
        </a>
      </div>

      <section class="roadmap-list">
        <div class="roadmap-item completed">
          <span class="roadmap-number">01</span>
          <div class="roadmap-copy">
            <strong>Основа платформы</strong>
            <span>Django, Svelte, PostgreSQL, Docker Compose и CI</span>
          </div>
          <span class="roadmap-state complete">Готово</span>
        </div>
        <div class="roadmap-item completed">
          <span class="roadmap-number">02</span>
          <div class="roadmap-copy">
            <strong>Доменная модель и мониторинг</strong>
            <span>Счета, котировки, свечи, позиции, ордера и история сделок</span>
          </div>
          <span class="roadmap-state complete">Готово</span>
        </div>
        <div class="roadmap-item current">
          <span class="roadmap-number">03</span>
          <div class="roadmap-copy">
            <strong>Торговый контур и Risk Manager</strong>
            <span>Демо-операции, лимиты, защита от дублей и аудит</span>
          </div>
          <span class="roadmap-state in-progress">Следующий этап</span>
        </div>
      </section>

      <footer class="page-footer">
        <span>MT Link — независимая торговая платформа</span>
        <span>Реальная торговля отключена</span>
      </footer>
    </section>
  </main>
</div>
