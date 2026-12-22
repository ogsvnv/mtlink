<script lang="ts">
  import { onMount } from "svelte";

  type ServiceStatus = "checking" | "online" | "error";

  let apiStatus = $state<ServiceStatus>("checking");
  let databaseStatus = $state<ServiceStatus>("checking");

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

  onMount(async () => {
    try {
      const response = await fetch("/api/v1/ready/");
      if (!response.ok) {
        throw new Error("API is not ready");
      }

      const payload: { database?: string } = await response.json();
      apiStatus = "online";
      databaseStatus = payload.database === "available" ? "online" : "error";
    } catch {
      apiStatus = "error";
      databaseStatus = "error";
    }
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
        <span>CORE PREVIEW</span>
      </div>
      <div class="sidebar-version">MT Link · 0.1.0</div>
    </div>
  </aside>

  <main class="main-content">
    <header class="topbar">
      <div class="breadcrumbs">Рабочее пространство <span>/</span> Обзор</div>
      <div class="topbar-right">
        <span class="mode-badge">ПРЕДПРОСМОТР</span>
        <div class="avatar" aria-label="Пользователь">U</div>
      </div>
    </header>

    <section class="page">
      <div class="page-heading">
        <div>
          <div class="eyebrow">ПАНЕЛЬ УПРАВЛЕНИЯ</div>
          <h1>Обзор платформы</h1>
          <p>Состояние MT Link и готовность основных компонентов.</p>
        </div>
        <div class="date-label">{today}</div>
      </div>

      <section class="welcome-card">
        <div class="welcome-copy">
          <span class="welcome-label">MT LINK CORE</span>
          <h2>Торговая платформа начинается здесь.</h2>
          <p>
            Сейчас создаётся независимое ядро. Сначала будут готовы управление
            счетами, рыночные данные и Demo Gateway. Подключение реальных
            брокеров появится отдельным этапом.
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
          <p>Проверка компонентов платформы</p>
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
            <span class="status-pill pending">Следующий этап</span>
          </div>
          <h3>Demo Gateway</h3>
          <p>Брокеронезависимый шлюз</p>
        </article>
      </div>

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
          <span class="roadmap-state in-progress">Следующий этап</span>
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
