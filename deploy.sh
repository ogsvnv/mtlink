#!/usr/bin/env bash
set -Eeuo pipefail

start_time=$SECONDS
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
log_dir="$repo_dir/logs"
mkdir -p "$log_dir"
deploy_log="$log_dir/deploy-$(date -u +%Y%m%dT%H%M%SZ).log"
exec > >(tee -a "$deploy_log") 2>&1

current_stage="Выбор ветки и сервера"
cancelled=0

finish_deploy() {
    local exit_code=$?
    trap - EXIT
    local elapsed=$((SECONDS - start_time))

    echo
    echo "============================================================"
    if [[ "$cancelled" -eq 1 ]]; then
        echo "DEPLOYMENT CANCELLED"
    elif [[ "$exit_code" -eq 0 ]]; then
        echo "DEPLOYMENT SUCCESSFUL"
    else
        echo "DEPLOYMENT FAILED"
        echo "Сбой на этапе: $current_stage"
        echo "Код ошибки: $exit_code"
    fi
    printf 'Общее время: %d мин %d сек.\n' "$((elapsed / 60))" "$((elapsed % 60))"
    echo "Лог: $deploy_log"
    echo "============================================================"
    exit "$exit_code"
}

trap finish_deploy EXIT

if (( $# > 2 )); then
    echo "Использование: $0 [ветка] [сервер]" >&2
    exit 2
fi

deploy_branch="${1:-${MTLINK_DEPLOY_BRANCH:-main}}"
deploy_server="${2:-${MTLINK_DEPLOY_SERVER:-lenovo}}"
remote_dir="${MTLINK_REMOTE_DIR:-~/Develop/mtlink}"

if [[ -t 0 ]]; then
    entered_branch=""
    read -r -p "Ветка для деплоя [$deploy_branch]: " entered_branch || true
    deploy_branch="${entered_branch:-$deploy_branch}"

    entered_server=""
    read -r -p "Сервер для деплоя [$deploy_server]: " entered_server || true
    deploy_server="${entered_server:-$deploy_server}"
fi

echo "Ветка: $deploy_branch"
echo "Сервер: $deploy_server"
echo "Каталог на сервере: $remote_dir"

if ! git check-ref-format --branch "$deploy_branch" >/dev/null 2>&1; then
    echo "Некорректное имя ветки: $deploy_branch" >&2
    exit 2
fi

if [[ ! "$deploy_server" =~ ^[A-Za-z0-9][A-Za-z0-9._@-]*$ ]]; then
    echo "Укажите имя сервера или hostname без пробелов и параметров: $deploy_server" >&2
    exit 2
fi

for command in git bash hostname; do
    command -v "$command" >/dev/null || {
        echo "Не найдена команда: $command" >&2
        exit 1
    }
done

local_hostname="$(hostname -s 2>/dev/null || true)"
local_fqdn="$(hostname -f 2>/dev/null || true)"
local_target=0
if [[ "$deploy_server" == "$local_hostname" ||
      "$deploy_server" == "$local_fqdn" ||
      "$deploy_server" == "localhost" ||
      "$deploy_server" == "127.0.0.1" ]]; then
    local_target=1
fi

if (( local_target )); then
    deployment_command=(bash -s -- "$deploy_branch" "$remote_dir")
    echo "Режим: локальный запуск на $local_hostname"
else
    command -v ssh >/dev/null || {
        echo "Не найдена команда: ssh" >&2
        exit 1
    }
    deployment_command=(
        ssh
        -o BatchMode=yes
        -o ConnectTimeout=10
        -o ServerAliveInterval=15
        -o ServerAliveCountMax=2
        "$deploy_server"
        bash -s -- "$deploy_branch" "$remote_dir"
    )
    echo "Режим: SSH-подключение к $deploy_server"
fi

repo_root="$(git -C "$repo_dir" rev-parse --show-toplevel 2>/dev/null)" || {
    echo "deploy.sh должен находиться в Git-репозитории." >&2
    exit 1
}
if [[ "$repo_root" != "$repo_dir" ]]; then
    echo "Запустите deploy.sh из корня репозитория MT Link." >&2
    exit 1
fi

if [[ -t 0 ]]; then
    confirmation=""
    read -r -p "Развернуть $deploy_branch на $deploy_server? [y/N]: " confirmation || true
    case "${confirmation,,}" in
        y|yes) ;;
        *)
            cancelled=1
            exit 0
            ;;
    esac
elif [[ "${MTLINK_DEPLOY_CONFIRM:-}" != "yes" ]]; then
    echo "Для запуска без терминала задайте MTLINK_DEPLOY_CONFIRM=yes." >&2
    exit 2
fi

current_stage="Проверка и обновление репозитория на $deploy_server"
echo
echo "[$current_stage]"

"${deployment_command[@]}" <<'REMOTE'
set -Eeuo pipefail

branch="$1"
remote_dir="$2"

case "$remote_dir" in
    "~")
        remote_dir="$HOME"
        ;;
    "~/"*)
        remote_dir="$HOME/${remote_dir#\~/}"
        ;;
    /*)
        ;;
    *)
        echo "Удалённый каталог должен быть абсолютным путём или начинаться с ~/." >&2
        exit 2
        ;;
esac

[[ -d "$remote_dir" ]] || {
    echo "Каталог проекта не найден: $remote_dir" >&2
    exit 1
}
[[ -f "$remote_dir/.env" && ! -L "$remote_dir/.env" ]] || {
    echo "В $remote_dir должен находиться обычный файл .env." >&2
    exit 1
}

for command in git docker curl flock; do
    command -v "$command" >/dev/null || {
        echo "Не найдена команда на сервере: $command" >&2
        exit 1
    }
done

cd -- "$remote_dir"
git rev-parse --is-inside-work-tree >/dev/null
git check-ref-format --branch "$branch" >/dev/null

origin_url="$(git remote get-url origin)"
case "$origin_url" in
    https://github.com/ogsvnv/mtlink|https://github.com/ogsvnv/mtlink.git|git@github.com:ogsvnv/mtlink.git|ssh://git@github.com/ogsvnv/mtlink.git)
        ;;
    *)
        echo "origin указывает не на ogsvnv/mtlink: $origin_url" >&2
        exit 1
        ;;
esac

if [[ -n "$(git status --porcelain --untracked-files=normal)" ]]; then
    echo "Рабочее дерево на сервере содержит незакоммиченные или неотслеживаемые изменения." >&2
    git status --short >&2
    exit 1
fi

git_dir="$(git rev-parse --absolute-git-dir)"
exec 9>"$git_dir/mtlink-deploy.lock"
flock -n 9 || {
    echo "На сервере уже выполняется деплой MT Link." >&2
    exit 1
}

docker info >/dev/null
docker compose version >/dev/null

git fetch --no-tags origin "refs/heads/$branch:refs/remotes/origin/$branch"

if git show-ref --verify --quiet "refs/heads/$branch"; then
    if ! git merge-base --is-ancestor "refs/heads/$branch" "refs/remotes/origin/$branch"; then
        echo "Локальная ветка $branch опережает origin или разошлась с ним. Автоматический сброс запрещён." >&2
        exit 1
    fi
    git switch "$branch"
else
    git switch --track --create "$branch" "origin/$branch"
fi

git pull --no-tags --no-rebase --ff-only origin "$branch"
deployed_sha="$(git rev-parse --short HEAD)"
echo "Исходный код обновлён: $branch ($deployed_sha)"

docker compose config --quiet

echo "Сборка Docker-образов..."
docker compose build

echo "Запуск Docker Compose..."
docker compose up -d --remove-orphans

wait_for_service() {
    local service="$1"
    local container=""
    local state=""
    local health=""

    for ((attempt = 1; attempt <= 45; attempt++)); do
        container="$(docker compose ps -q "$service" | head -n 1)"
        if [[ -n "$container" ]]; then
            state="$(docker inspect --format '{{.State.Status}}' "$container")"
            health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container")"
            if [[ "$state" == "running" && ( "$health" == "healthy" || "$health" == "none" ) ]]; then
                echo "Сервис $service: $state ($health)"
                return 0
            fi
        fi
        sleep 2
    done

    echo "Сервис $service не перешёл в рабочее состояние." >&2
    docker compose ps --all >&2
    return 1
}

wait_for_http() {
    local url="$1"
    local attempts="$2"

    for ((attempt = 1; attempt <= attempts; attempt++)); do
        if curl --fail --silent "$url" >/dev/null 2>&1; then
            echo "HTTP OK: $url"
            return 0
        fi
        sleep 2
    done

    echo "Сервис не ответил: $url" >&2
    curl --fail --show-error "$url" >/dev/null || true
    return 1
}

for service in db mt5-adapter backend frontend; do
    wait_for_service "$service"
done

wait_for_http "http://127.0.0.1:8000/api/v1/ready/" 45
wait_for_http "http://127.0.0.1:5173/" 30

docker compose exec -T backend python manage.py check
docker compose ps --all

echo "Деплой завершён: $branch ($deployed_sha)"
echo "Backend: http://127.0.0.1:8000"
echo "Frontend: http://127.0.0.1:5173"
echo "Миграции выполняются командой запуска backend из compose.yaml; автоматический откат БД не выполняется."
REMOTE

if (( local_target )); then
    echo "Локальный компьютер подтвердил успешный запуск MT Link."
else
    echo "Удалённый сервер подтвердил успешный запуск MT Link."
fi

