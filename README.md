# MT Link

Самостоятельная веб-платформа для мониторинга торговых счетов, управления торговыми операциями и запуска Python-советников.

## Принцип разработки

Сначала создаётся broker-neutral ядро MT Link и Demo Gateway. Интеграция с MT5 и другими реальными брокерами выполняется позднее через отдельные адаптеры.

MT Link не требует установленного терминала MetaTrader 5 и не исполняет MQL5/EX5. Реальная торговля выключена по умолчанию.

## Архитектура

- Backend: Django + Django REST Framework.
- Frontend: Svelte 5 + TypeScript.
- Database: PostgreSQL.
- Gateway: независимый read-only контракт и Demo Gateway.
- Demo Gateway предоставляет персональные тестовые счета и не подключается к внешним брокерам.
- Real broker adapters: отдельные модули после готовности ядра.
- Strategy Runner: изолированное исполнение Python-советников (последующий этап).

## Документация

- [Спецификация](docs/SPECIFICATION.md)
- [Архитектура](docs/ARCHITECTURE.md)
- [API](docs/API.md)
- [Дорожная карта](docs/ROADMAP.md)
- [Правила разработки](AGENTS.md)

## Локальный запуск

Скопируйте `.env.example` в `.env`, задайте локальный пароль PostgreSQL и секрет Django, затем выполните:

~~~bash
docker compose up --build
docker compose exec backend python manage.py createsuperuser
~~~

После создания администратора войдите через:

http://localhost:5173/admin/login/?next=/

В dashboard нажмите «Создать демо-счёт». Для каждого пользователя создаётся собственный демо-счёт; повторный запрос не создаёт дубликат.

Frontend: http://localhost:5173  
Backend API health: http://localhost:8000/api/v1/health/  
Backend readiness: http://localhost:8000/api/v1/ready/  
Django admin: http://localhost:8000/admin/

## Статус

Этапы 0–2 завершены: работают доменная модель, Demo Gateway и кабинет мониторинга с котировками, синтетическими свечами, позициями, ордерами и историей сделок. Следующий этап — торговый контур и Risk Manager. Реальные брокерские адаптеры и торговые операции пока не подключены.
