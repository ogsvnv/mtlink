<script lang="ts">
  import { onMount } from "svelte";

  type ServiceStatus = "checking" | "online" | "error";
  type AccountStatus = "loading" | "ready" | "auth" | "error";

  type Account = {
    id: string;
    name: string;
    environment: string;
    external_id: string;
    currency: string;
    connection_status: string;
    broker: { name: string; slug: string };
    snapshot: {
      balance: string;
      equity: string;
      margin: string;
      free_margin: string;
      currency: string;
      observed_at: string;
      source: string;
    } | null;
  };

  type Quote = {
    id: string;
    symbol: string;
    bid: string;
    ask: string;
    observed_at: string;
  };

  let apiStatus = $state<ServiceStatus>("checking");
  let databaseStatus = $state<ServiceStatus>("checking");
  let gatewayStatus = $state<ServiceStatus>("checking");
  let accountStatus = $state<AccountStatus>("loading");
  let accounts = $state<Account[]>([]);
  let quotes = $state<Quote[]>([]);
  let positionsCount = $state(0);
  let creatingDemo = $state(false);
  let accountError = $state("");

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

  function readCookie(name: string): string {
    const prefix = `${name}=`;
    const entry = document.cookie.split("; ").find((item) => item.startsWith(prefix));
    return entry ? decodeURIComponent(entry.slice(prefix.length)) : "";
  }

  async function loadAccountData(accountId: string): Promise<void> {
    const [quoteResponse, positionResponse] = await Promise.all([
      fetch(`/api/v1/accounts/${accountId}/quotes/`, { credentials: "same-origin" }),
      fetch(`/api/v1/accounts/${accountId}/positions/`, { credentials: "same-origin" }),
    ]);

    if (!quoteResponse.ok || !positionResponse.ok) {
      throw new Error("Не удалось загрузить данные демо-счёта.");
    }

    const quotePayload = await quoteResponse.json();
    const positionPayload = await positionResponse.json();
    quotes = quotePayload.results;
    positionsCount = positionPayload.results.length;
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
        positionsCount = 0;
        return;
      }

      if (!response.ok) {
        throw new Error("Не удалось получить список счетов.");
      }

      accounts = await response.json();
      accountStatus = "ready";
      gatewayStatus = accounts.length > 0 ? "online" : "checking";

      if (accounts.length > 0) {
        await loadAccountData(accounts[0].id);
      } else {
        quotes = [];
        positionsCount = 0;
      }
    } catch (error) {
      accountStatus = "error";
      gatewayStatus = "error";
      accountError = error instanceof Error ? error.message : "Ошибка загрузки счетов.";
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
      <div class="sidebar-version">MT Link · 0.2.0</div>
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
          <p>Состояние MT Link и данные подключённых демонстрационных счетов.</p>
        </div>
        <div class="date-label">{today}</div>
      </div>

      <section class="welcome-card">
        <div class="welcome-copy">
          <span class="welcome-label">MT LINK CORE</span>
          <h2>Единая платформа для торговых счетов и стратегий.</h2>
          <p>
            Ядро MT Link работает независимо от брокеров. Демо-счета обслуживаются
            собственным Gateway; реальные интеграции будут подключаться отдельно.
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
          <p>Данные загружаются через Gateway API</p>
        </div>
        {#if accountStatus === "ready"}
          <button class="primary-button" onclick={createDemoAccount} disabled={creatingDemo}>
            {creatingDemo ? "Обновление…" : accounts.length ? "Обновить демо-данные" : "Добавить демо-счёт"}
          </button>
        {/if}
      </div>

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
          <p>Создайте персональный демонстрационный счёт с тестовыми котировками и историей.</p>
          <button class="primary-button" onclick={createDemoAccount} disabled={creatingDemo}>
            {creatingDemo ? "Создание…" : "Создать демо-счёт"}
          </button>
        </div>
      {:else}
        {#each accounts as account}
          <article class="account-card">
            <div class="account-card-header">
              <div>
                <span class="account-broker">{account.broker.name} · {account.environment.toUpperCase()}</span>
                <h3>{account.name}</h3>
                <span class="account-id">{account.external_id}</span>
              </div>
              <span class={account.connection_status === "connected" ? "connection-badge connected" : "connection-badge"}>
                {account.connection_status === "connected" ? "Подключён" : account.connection_status}
              </span>
            </div>
            <div class="account-metrics">
              <div><span>Balance</span><strong>{formatMoney(account.snapshot?.balance, account.currency || "USD")}</strong></div>
              <div><span>Equity</span><strong>{formatMoney(account.snapshot?.equity, account.currency || "USD")}</strong></div>
              <div><span>Margin</span><strong>{formatMoney(account.snapshot?.margin, account.currency || "USD")}</strong></div>
              <div><span>Free margin</span><strong>{formatMoney(account.snapshot?.free_margin, account.currency || "USD")}</strong></div>
              <div><span>Открытые позиции</span><strong>{positionsCount}</strong></div>
            </div>
            <div class="data-source">
              Источник: {account.snapshot?.source ?? "—"}
              <span>Обновлено: {account.snapshot?.observed_at ? new Date(account.snapshot.observed_at).toLocaleString("ru-RU") : "—"}</span>
            </div>
          </article>
        {/each}
        {#if quotes.length > 0}
          <div class="section-heading quote-heading">
            <div>
              <h2>Котировки</h2>
              <p>Последние значения от Demo Gateway</p>
            </div>
          </div>
          <div class="quote-table-wrap">
            <table class="quote-table">
              <thead><tr><th>Инструмент</th><th>Bid</th><th>Ask</th></tr></thead>
              <tbody>
                {#each quotes as quote}
                  <tr><td>{quote.symbol}</td><td>{quote.bid}</td><td>{quote.ask}</td></tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
        {#if accountError}
          <p class="inline-error">{accountError}</p>
        {/if}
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
        <div class="roadmap-item current">
          <span class="roadmap-number">02</span>
          <div class="roadmap-copy">
            <strong>Доменная модель и Demo Gateway</strong>
            <span>Счета, инструменты, позиции и демонстрационные данные</span>
          </div>
          <span class="roadmap-state in-progress">В работе</span>
        </div>
        <div class="roadmap-item">
          <span class="roadmap-number">03</span>
          <div class="roadmap-copy">
            <strong>Торговый контур и Risk Manager</strong>
            <span>Демо-операции, лимиты и аудит</span>
          </div>
          <span class="roadmap-state planned">Запланировано</span>
        </div>
      </section>

      <footer class="page-footer">
        <span>MT Link — независимая торговая платформа</span>
        <span>Реальная торговля отключена</span>
      </footer>
    </section>
  </main>
</div>
