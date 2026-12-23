# MT Link

Самостоятельная веб-платформа для мониторинга торговых счетов, управления торговыми операциями и запуска Python-советников.

## Принцип разработки

Сначала создаётся broker-neutral ядро MT Link и Demo Gateway. Интеграция с MT5 и другими реальными брокерами выполняется позднее через отдельные адаптеры.

MT Link не требует установленного терминала MetaTrader 5 и не исполняет MQL5/EX5. Реальная торговля выключена по умолчанию.

## Архитектура

- Backend: Django + Django REST Framework.
- Frontend: Svelte 5 + TypeScript.
- Database: PostgreSQL.
- Gateway: broker-neutral контракт чтения и исполнения; адаптеры изолированы друг от друга.
- Demo Gateway предоставляет персональные тестовые счета и симулирует исполнение команд в PostgreSQL без внешних подключений.
- MT5 Gateway подключается к демо-счёту через внутренний Go-сервис и поддерживает read-only синхронизацию. Торговые методы отключены; проверка реального соединения с Alfa Forex ещё не проводилась.
- MT5: Go transport bridge и Django read-only Gateway для MT5 Web Terminal; live-подключение к Alfa Forex ожидает интеграционной проверки.
- Strategy Runner: изолированное исполнение Python-советников (последующий этап).

## Документация

- [Спецификация](docs/SPECIFICATION.md)
- [Архитектура](docs/ARCHITECTURE.md)
- [API](docs/API.md)
- [Дорожная карта](docs/ROADMAP.md)
- [Правила разработки](AGENTS.md)

## Локальный запуск

Скопируйте `.env.example` в `.env`. Задайте пароль PostgreSQL, секрет Django, Bearer token адаптера и Fernet key для шифрования брокерских паролей. `CSRF_TRUSTED_ORIGINS` должен содержать точный origin браузерного frontend; для локального Vite в шаблоне указаны `http://localhost:5173` и `http://127.0.0.1:5173`. При развёртывании замените их на фактический HTTPS-origin. Сгенерировать ключ можно командой:

~~~bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
~~~

Сохраняйте Fernet key отдельно от БД и не меняйте без процедуры повторного шифрования credentials. Затем выполните:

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

Этапы 0–2 завершены. На этапе 3 реализованы Demo Buy/Sell, полное и частичное закрытие позиций, автоматическое исполнение LIMIT/STOP ордеров по обновлённым котировкам, изменение SL/TP открытых позиций через Risk Manager, лимиты убытка и просадки, требованиями к SL/TP, Idempotency-Key, аудитом и аварийной остановкой. Реальные брокеры и live-торговля не подключены.


## Подключение MT5 demo-счёта

Сначала выполните миграции, затем используйте `POST /api/v1/accounts/` с `broker_id` из `GET /api/v1/brokers/`, точным именем MT5-сервера, логином и паролем демо-счёта. Пароль шифруется до записи в БД и не возвращается API. Для установления сессии выполните `POST /api/v1/accounts/{account_id}/test-connection/`.

MT5 Gateway на этой стадии только читает данные счёта, инструменты, котировки, позиции, активные ордера, сделки и свечи. Он не принимает реальные счета и не выполняет торговые операции.
