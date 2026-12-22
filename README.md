# MT Link

Самостоятельная веб-платформа для мониторинга торговых счетов, управления торговыми операциями и запуска Python-советников.

## Принцип разработки

Сначала создаётся broker-neutral ядро MT Link и Demo Gateway. Интеграция с MT5 и другими реальными брокерами выполняется позднее через отдельные адаптеры.

MT Link не требует установленного терминала MetaTrader 5 и не исполняет MQL5/EX5. Реальная торговля выключена по умолчанию.

## Архитектура

- Backend: Django + Django REST Framework.
- Frontend: Svelte + TypeScript.
- Database: PostgreSQL.
- Gateway: независимый контракт и Demo Gateway.
- Real broker adapters: отдельные подключаемые модули после готовности ядра.
- Strategy Runner: изолированное исполнение Python-советников.

## Документация

- [Спецификация](docs/SPECIFICATION.md)
- [Архитектура](docs/ARCHITECTURE.md)
- [API](docs/API.md)
- [Дорожная карта](docs/ROADMAP.md)
- [Правила разработки](AGENTS.md)

## Локальный запуск

Скопируйте `.env.example` в `.env`, задайте локальный пароль PostgreSQL и секрет Django, затем выполните:

```bash
docker compose up --build
```

Frontend: http://localhost:5173  
Backend API health: http://localhost:8000/api/v1/health/  
Backend readiness: http://localhost:8000/api/v1/ready/  
Django admin: http://localhost:8000/admin/

## Статус

Основа MT Link запускается локально через Docker Compose. Следующий этап — доменная модель и Demo Gateway. Реальные брокерские адаптеры пока не подключены.
