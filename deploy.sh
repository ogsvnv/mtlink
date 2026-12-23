#!/usr/bin/env bash
set -Eeuo pipefail

start_time=$SECONDS
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
log_dir="$repo_dir/logs"
mkdir -p "$log_dir"
umask 077
deploy_log="$log_dir/deploy-$(date -u +%Y%m%dT%H%M%SZ)-$$.log"
exec > >(tee -a "$deploy_log") 2>&1

current_stage="Инициализация"
last_completed_stage="—"
cancelled=0
stage_number=0
stage_total=15
color_enabled=0
[[ -t 1 && "${TERM:-}" != "dumb" && -z "${NO_COLOR:-}" ]] && color_enabled=1

print_status() {
    local color="$1"
    shift
    if (( color_enabled )); then
        printf '\033[%sm%s\033[0m\n' "$color" "$*"
    else
        printf '%s\n' "$*"
    fi
}

finish_deploy() {
    local exit_code=$?
    trap - EXIT
    local elapsed=$((SECONDS - start_time))
    echo
    echo "============================================================"
    if (( cancelled )); then
        echo "DEPLOYMENT CANCELLED"
        echo "Развёртывание отменено пользователем."
    elif (( exit_code == 0 )); then
        print_status "1;32" "DEPLOYMENT SUCCESSFUL"
        printf 'Все %d этапов завершены успешно.\n' "$stage_total"
        echo "Ветка: $deploy_branch"
        echo "Сервер: $deploy_server"
        echo "Каталог: $remote_dir"
    else
        print_status "1;31" "DEPLOYMENT FAILED"
        echo "Сбой на этапе: $current_stage"
        echo "Последний успешный этап: $last_completed_stage"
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
    read -r -p "Ветка для деплоя [$deploy_branch]: " input_branch || true
    deploy_branch="${input_branch:-$deploy_branch}"
    read -r -p "Сервер для деплоя [$deploy_server]: " input_server || true
    deploy_server="${input_server:-$deploy_server}"
fi

echo "============================================================"
echo "MT LINK — DEPLOYMENT"
echo "============================================================"
echo "Ветка: $deploy_branch"
echo "Сервер: $deploy_server"
echo "Каталог: $remote_dir"
echo "Лог: $deploy_log"

if ! git check-ref-format --branch "$deploy_branch" >/dev/null 2>&1; then
    echo "Некорректное имя ветки: $deploy_branch" >&2
    exit 2
fi
if [[ ! "$deploy_server" =~ ^[A-Za-z0-9][A-Za-z0-9._@-]*$ ]]; then
    echo "Некорректное имя сервера: $deploy_server" >&2
    exit 2
fi

for command in git bash hostname; do
    command -v "$command" >/dev/null || {
        echo "Не найдена команда: $command" >&2
        exit 1
    }
done

repo_root="$(git -C "$repo_dir" rev-parse --show-toplevel 2>/dev/null)" || {
    echo "deploy.sh должен находиться в Git-репозитории." >&2
    exit 1
}
[[ "$repo_root" == "$repo_dir" ]] || {
    echo "Запустите deploy.sh из корня репозитория MT Link." >&2
    exit 1
}

local_hostname="$(hostname -s 2>/dev/null || true)"
local_fqdn="$(hostname -f 2>/dev/null || true)"
ssh_hostname=""
if command -v ssh >/dev/null; then
    ssh_hostname="$(ssh -G "$deploy_server" 2>/dev/null | awk '$1 == "hostname" {print $2; exit}' || true)"
fi

local_target=0
server_lower="$(printf '%s' "$deploy_server" | tr '[:upper:]' '[:lower:]')"
local_hostname_lower="$(printf '%s' "$local_hostname" | tr '[:upper:]' '[:lower:]')"
local_fqdn_lower="$(printf '%s' "$local_fqdn" | tr '[:upper:]' '[:lower:]')"
ssh_hostname_lower="$(printf '%s' "$ssh_hostname" | tr '[:upper:]' '[:lower:]')"

if [[ "$server_lower" == "$local_hostname_lower" ||
      "$server_lower" == "$local_fqdn_lower" ||
      "$ssh_hostname_lower" == "$local_hostname_lower" ||
      "$ssh_hostname_lower" == "$local_fqdn_lower" ||
      "$server_lower" == "localhost" ||
      "$server_lower" == "127.0.0.1" ||
      "$ssh_hostname_lower" == "localhost" ||
      "$ssh_hostname_lower" == "127.0.0.1" ]]; then
    local_target=1
fi

if (( ! local_target )) && command -v getent >/dev/null; then
    local_addresses="$(hostname -I 2>/dev/null || true)"
    for candidate in "$deploy_server" "$ssh_hostname"; do
        [[ -n "$candidate" ]] || continue
        while IFS= read -r candidate_ip; do
            [[ -n "$candidate_ip" ]] || continue
            for local_ip in $local_addresses; do
                if [[ "$candidate_ip" == "$local_ip" ]]; then
                    local_target=1
                    break 3
                fi
            done
        done < <(getent ahostsv4 "$candidate" 2>/dev/null | awk '{print $1}' | sort -u)
    done
fi

if (( local_target )); then
    deployment_command=(bash -s -- "$deploy_branch" "$remote_dir")
    echo "Режим: локальный запуск на $local_hostname"
else
    command -v ssh >/dev/null || {
        echo "Не найдена команда: ssh" >&2
        exit 1
    }
    printf -v remote_command 'bash -s -- %q %q' "$deploy_branch" "$remote_dir"
    deployment_command=(
        ssh -T -o BatchMode=yes -o ConnectTimeout=10
        -o ServerAliveInterval=15 -o ServerAliveCountMax=2
        "$deploy_server" "$remote_command"
    )
    echo "Режим: SSH-подключение к $deploy_server"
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

remote_script=$(cat <<'REMOTE'
set -Eeuo pipefail

branch="$1"
remote_dir="$2"
current_stage="Инициализация"
last_completed_stage="—"
stage_number=0
stage_total=15

run_step() {
    local label="$1"
    shift
    local started=$SECONDS
    local status=0
    current_stage="$label"
    stage_number=$((stage_number + 1))
    printf '[%02d/%02d] START %s\n' "$stage_number" "$stage_total" "$label"
    if "$@"; then
        last_completed_stage="$label"
        printf '[%02d/%02d] OK    %s (%d сек.)\n' \
            "$stage_number" "$stage_total" "$label" "$((SECONDS - started))"
    else
        status=$?
        printf '[%02d/%02d] FAIL  %s (код %d)\n' \
            "$stage_number" "$stage_total" "$label" "$status" >&2
        return "$status"
    fi
}

on_error() {
    local status=$?
    trap - ERR
    echo "Ошибка на этапе: $current_stage (код $status)." >&2
    echo "Последний успешный этап: $last_completed_stage." >&2
    docker compose ps --all >&2 || true
    exit "$status"
}
trap on_error ERR

resolve_remote_dir() {
    case "$1" in
        "~") printf '%s\n' "$HOME" ;;
        "~/"*) printf '%s/%s\n' "$HOME" "${1:2}" ;;
        /*) printf '%s\n' "$1" ;;
        *)
            echo "Каталог должен быть абсолютным путём или начинаться с ~/." >&2
            return 2
            ;;
    esac
}

resolve_project_dir() {
    remote_dir="$(resolve_remote_dir "$remote_dir")" || return $?
    [[ -d "$remote_dir" ]] || {
        echo "Каталог проекта не найден: $remote_dir" >&2
        return 1
    }
    [[ -f "$remote_dir/.env" && ! -L "$remote_dir/.env" ]] || {
        echo "В $remote_dir должен находиться обычный файл .env." >&2
        return 1
    }
    for required_command in git docker curl flock; do
        command -v "$required_command" >/dev/null || {
            echo "Не найдена команда: $required_command" >&2
            return 1
        }
    done
}

validate_checkout() {
    cd -- "$remote_dir" || return $?
    git rev-parse --is-inside-work-tree >/dev/null || return $?
    git check-ref-format --branch "$branch" >/dev/null || return $?
    local origin_url
    origin_url="$(git remote get-url origin)" || return $?
    case "$origin_url" in
        https://github.com/ogsvnv/mtlink|https://github.com/ogsvnv/mtlink.git|git@github.com:ogsvnv/mtlink|git@github.com:ogsvnv/mtlink.git|ssh://git@github.com/ogsvnv/mtlink.git) ;;
        *)
            echo "origin указывает не на ogsvnv/mtlink: $origin_url" >&2
            return 1
            ;;
    esac
    if [[ -n "$(git status --porcelain --untracked-files=normal)" ]]; then
        echo "Рабочее дерево содержит незакоммиченные или неотслеживаемые изменения." >&2
        git status --short >&2
        return 1
    fi
}

prepare_runtime() {
    local git_dir
    git_dir="$(git rev-parse --absolute-git-dir)" || return $?
    exec 9>"$git_dir/mtlink-deploy.lock" || return $?
    flock -n 9 || {
        echo "На сервере уже выполняется деплой MT Link." >&2
        return 1
    }
    docker info >/dev/null || return $?
    docker compose version >/dev/null || return $?
}

update_source() {
    git fetch --no-tags origin "+refs/heads/$branch:refs/remotes/origin/$branch" || return $?
    if git show-ref --verify --quiet "refs/heads/$branch"; then
        if ! git merge-base --is-ancestor "refs/heads/$branch" "refs/remotes/origin/$branch"; then
            echo "Локальная ветка $branch разошлась с origin. Автоматический сброс запрещён." >&2
            return 1
        fi
        git switch "$branch" || return $?
    else
        git switch --track --create "$branch" "origin/$branch" || return $?
    fi
    git pull --no-tags --no-rebase --ff-only origin "$branch" || return $?
    printf 'Исходный код: %s (%s)\n' "$branch" "$(git rev-parse --short HEAD)"
}

wait_for_service() {
    local service="$1"
    local require_health="$2"
    local container state health
    for ((attempt = 1; attempt <= 45; attempt++)); do
        container="$(docker compose ps -q "$service" | head -n 1)"
        if [[ -n "$container" ]]; then
            state="$(docker inspect --format '{{.State.Status}}' "$container" 2>/dev/null || true)"
            health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container" 2>/dev/null || true)"
            if [[ "$state" == running ]]; then
                if [[ "$health" == healthy || ( "$health" == none && "$require_health" == 0 ) ]]; then
                    echo "Сервис $service готов ($health)."
                    return 0
                fi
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
        if curl --fail --silent --show-error --max-time 5 "$url" >/dev/null 2>&1; then
            echo "HTTP OK: $url"
            return 0
        fi
        sleep 2
    done
    echo "Сервис не ответил: $url" >&2
    return 1
}

show_summary() {
    docker compose ps --all || return $?
    printf 'Деплой завершён: %s (%s)\n' "$branch" "$(git rev-parse --short HEAD)"
    echo "Frontend: http://127.0.0.1:5173/"
    echo "Backend API: http://127.0.0.1:8000/api/v1/ready/"
    echo "Миграции выполняются командой запуска backend из compose.yaml."
    echo "Автоматический откат БД не выполняется."
}

run_step "Каталог проекта и файл .env" resolve_project_dir
run_step "Git remote и чистота рабочей копии" validate_checkout
run_step "Блокировка деплоя и доступность Docker" prepare_runtime
run_step "Обновление исходного кода ($branch)" update_source
run_step "Проверка конфигурации Docker Compose" docker compose config --quiet
run_step "Сборка Docker-образов" docker compose build
run_step "Запуск Docker Compose" docker compose up -d --remove-orphans
run_step "Готовность PostgreSQL" wait_for_service db 1
run_step "Готовность MT5 Adapter" wait_for_service mt5-adapter 1
run_step "Готовность Backend" wait_for_service backend 0
run_step "Готовность Frontend" wait_for_service frontend 0
run_step "Проверка готовности API" wait_for_http http://127.0.0.1:8000/api/v1/ready/ 45
run_step "Проверка HTTP Frontend" wait_for_http http://127.0.0.1:5173/ 30
run_step "Django system check" docker compose exec -T backend python manage.py check
run_step "Итоговое состояние сервисов" show_summary
REMOTE
)
remote_script="${remote_script}"

current_stage="Выполнение этапов на целевом сервере"
last_completed_stage="Подготовка и подтверждение"
echo "Запуск развёртывания..."
if printf '%s\n' "$remote_script" | "${deployment_command[@]}"; then
    echo "Целевой сервер подтвердил успешное выполнение всех этапов."
else
    status=$?
    echo "Развёртывание завершилось с ошибкой (код $status)." >&2
    exit "$status"
fi
