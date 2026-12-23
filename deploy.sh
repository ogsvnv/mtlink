#!/usr/bin/env bash
set -Eeuo pipefail

# Run a snapshot: updating the checkout must not replace the script being read.
if [[ "${MTLINK_DEPLOY_SNAPSHOT:-}" != 1 ]]; then
    exec env MTLINK_DEPLOY_SNAPSHOT=1 bash -c "$(cat -- "${BASH_SOURCE[0]}")" "${BASH_SOURCE[0]}" "$@"
fi

start_time=$SECONDS
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
log_dir="$repo_dir/logs"
mkdir -p "$log_dir"
deploy_log="$log_dir/deploy-$(date -u +%Y%m%dT%H%M%SZ).log"

tty_device=""
if [[ -t 1 ]]; then
    tty_device="$(tty 2>/dev/null || true)"
fi

exec > >(tee -a "$deploy_log") 2>&1
exec 4>>"$deploy_log"

current_stage="Инициализация"
cancelled=0
stage_total=15
stage_count=0
completed_steps=0
spinner_pid=""
color_enabled=0
if [[ -n "$tty_device" && "${TERM:-}" != "dumb" && -z "${NO_COLOR:-}" ]]; then
    color_enabled=1
fi

stop_spinner() {
    if [[ -n "$spinner_pid" ]]; then
        kill "$spinner_pid" 2>/dev/null || true
        wait "$spinner_pid" 2>/dev/null || true
        spinner_pid=""
        [[ -n "$tty_device" ]] && printf '\r\033[2K' >"$tty_device"
    fi
}

start_spinner() {
    local label="$1"
    [[ -n "$tty_device" ]] || return 0

    stop_spinner
    (
        local frames=('⠋' '⠙' '⠹' '⠸' '⠼' '⠴' '⠦' '⠧' '⠇' '⠏')
        local index=0
        while true; do
            if (( color_enabled )); then
                printf '\r\033[2K\033[36m%s\033[0m %s' \
                    "${frames[index]}" "$label" >"$tty_device"
            else
                printf '\r\033[2K%s %s' "${frames[index]}" "$label" >"$tty_device"
            fi
            index=$(((index + 1) % ${#frames[@]}))
            sleep 0.12
        done
    ) &
    spinner_pid=$!
}

show_step_status() {
    local status="$1"
    local number="$2"
    local label="$3"
    local detail="${4:-}"
    local symbol="✓"
    local color="32"
    local plain="[$number/$stage_total] $symbol $label"

    if [[ "$status" == "FAILURE" ]]; then
        symbol="✗"
        color="31"
        plain="[$number/$stage_total] $symbol $label (код: $detail)"
    elif [[ -n "$detail" ]]; then
        plain="[$number/$stage_total] $symbol $label ($detail сек.)"
    fi

    if [[ -n "$tty_device" ]]; then
        if (( color_enabled )); then
            printf '\033[%sm%s\033[0m\n' "$color" "$plain" >"$tty_device"
        else
            printf '%s\n' "$plain" >"$tty_device"
        fi
        printf '%s\n' "$plain" >&4
    else
        printf '%s\n' "$plain"
    fi
}

finish_deploy() {
    local exit_code=$?
    trap - EXIT
    stop_spinner
    local elapsed=$((SECONDS - start_time))

    echo
    echo "============================================================"
    if [[ "$cancelled" -eq 1 ]]; then
        echo "DEPLOYMENT CANCELLED"
        echo "Развёртывание отменено пользователем."
    elif [[ "$exit_code" -eq 0 ]]; then
        echo "DEPLOYMENT SUCCESSFUL"
        printf 'Этапы: %d/%d завершены успешно.\n' "$completed_steps" "$stage_total"
        echo "Ветка: $deploy_branch"
        echo "Сервер: $deploy_server"
        echo "Каталог: $remote_dir"
        echo "Frontend: http://127.0.0.1:5173/"
        echo "Backend API: http://127.0.0.1:8000/api/v1/ready/"
    else
        echo "DEPLOYMENT FAILED"
        echo "Сбой на этапе: $current_stage"
        echo "Успешно завершено этапов: $completed_steps из $stage_total"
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

echo "============================================================"
echo "MT LINK — DEPLOYMENT"
echo "============================================================"
echo "Ветка: $deploy_branch"
echo "Сервер: $deploy_server"
echo "Каталог: $remote_dir"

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

repo_root="$(git -C "$repo_dir" rev-parse --show-toplevel 2>/dev/null)" || {
    echo "deploy.sh должен находиться в Git-репозитории." >&2
    exit 1
}
if [[ "$repo_root" != "$repo_dir" ]]; then
    echo "Запустите deploy.sh из корня репозитория MT Link." >&2
    exit 1
fi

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

current_stage="Подключение к целевому серверу"
printf 'Запуск этапов развёртывания: %d\n' "$stage_total"

exec {remote_fd}< <("${deployment_command[@]}" <<'REMOTE'
set -Eeuo pipefail

branch="$1"
remote_dir="$2"

emit_event() {
    printf '__MTLINK_DEPLOY_EVENT__|%s|%s|%s\n' "$1" "$2" "$3"
}

run_step() {
    local label="$1"
    shift
    local step_started=$SECONDS
    local command_status=0

    emit_event START "$label" ""
    if "$@"; then
        emit_event SUCCESS "$label" "$((SECONDS - step_started))"
        return 0
    else
        command_status=$?
        emit_event FAILURE "$label" "$command_status"
        return "$command_status"
    fi
}

resolve_remote_dir() {
    local path="$1"

    case "$path" in
        "~") printf '%s\n' "$HOME" ;;
        "~/"*) printf '%s/%s\n' "$HOME" "${path:2}" ;;
        /*) printf '%s\n' "$path" ;;
        *)
            echo "Удалённый каталог должен быть абсолютным путём или начинаться с ~/." >&2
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

    origin_url="$(git remote get-url origin)" || return $?
    case "$origin_url" in
        https://github.com/ogsvnv/mtlink|https://github.com/ogsvnv/mtlink.git|git@github.com:ogsvnv/mtlink.git|ssh://git@github.com/ogsvnv/mtlink.git)
            ;;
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
    git fetch --no-tags origin "refs/heads/$branch:refs/remotes/origin/$branch" || return $?

    if git show-ref --verify --quiet "refs/heads/$branch"; then
        if ! git merge-base --is-ancestor "refs/heads/$branch" "refs/remotes/origin/$branch"; then
            echo "Локальная ветка $branch опережает origin или разошлась с ним. Автоматический сброс запрещён." >&2
            return 1
        fi
        git switch "$branch" || return $?
    else
        git switch --track --create "$branch" "origin/$branch" || return $?
    fi

    git pull --no-tags --no-rebase --ff-only origin "$branch" || return $?
    deployed_sha="$(git rev-parse --short HEAD)" || return $?
    echo "Исходный код обновлён: $branch ($deployed_sha)"
}

wait_for_service() {
    local service="$1"
    local container=""
    local state=""
    local health=""

    for ((attempt = 1; attempt <= 45; attempt++)); do
        container="$(docker compose ps -q "$service" | head -n 1)"
        if [[ -n "$container" ]]; then
            state="$(docker inspect --format '{{.State.Status}}' "$container" 2>/dev/null || true)"
            health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$container" 2>/dev/null || true)"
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

show_summary() {
    docker compose ps --all || return $?
    deployed_sha="$(git rev-parse --short HEAD)" || return $?
    echo "Деплой завершён: $branch ($deployed_sha)"
    echo "Frontend: http://127.0.0.1:5173"
    echo "Backend: http://127.0.0.1:8000"
    echo "Миграции выполняются командой запуска backend из compose.yaml; автоматический откат БД не выполняется."
}

run_step "Каталог проекта и файл .env" resolve_project_dir
run_step "Git remote и чистота рабочей копии" validate_checkout
run_step "Блокировка деплоя и доступность Docker" prepare_runtime
run_step "Обновление исходного кода ($branch)" update_source
run_step "Проверка конфигурации Docker Compose" docker compose config --quiet
run_step "Сборка Docker-образов" docker compose build
run_step "Запуск Docker Compose" docker compose up -d --remove-orphans
run_step "Готовность PostgreSQL" wait_for_service db
run_step "Готовность MT5 Adapter" wait_for_service mt5-adapter
run_step "Готовность Backend" wait_for_service backend
run_step "Готовность Frontend" wait_for_service frontend
run_step "Проверка готовности API" wait_for_http "http://127.0.0.1:8000/api/v1/ready/" 45
run_step "Проверка HTTP Frontend" wait_for_http "http://127.0.0.1:5173/" 30
run_step "Django system check" docker compose exec -T backend python manage.py check
run_step "Итоговое состояние сервисов" show_summary
REMOTE
)

remote_pid=$!
while IFS= read -r output_line <&"$remote_fd" || [[ -n "$output_line" ]]; do
    if [[ "$output_line" == "__MTLINK_DEPLOY_EVENT__|"* ]]; then
        IFS='|' read -r event_prefix event_type event_label event_detail <<<"$output_line"
        case "$event_type" in
            START)
                stop_spinner
                stage_count=$((stage_count + 1))
                current_stage="$event_label"
                printf '[%02d/%02d] START %s\n' "$stage_count" "$stage_total" "$event_label" >&4
                if [[ -n "$tty_device" ]]; then
                    start_spinner "[$stage_count/$stage_total] $event_label"
                else
                    printf '[%02d/%02d] ... %s\n' "$stage_count" "$stage_total" "$event_label"
                fi
                ;;
            SUCCESS)
                stop_spinner
                completed_steps=$((completed_steps + 1))
                show_step_status SUCCESS "$stage_count" "$event_label" "$event_detail"
                ;;
            FAILURE)
                stop_spinner
                current_stage="$event_label"
                show_step_status FAILURE "$stage_count" "$event_label" "$event_detail"
                ;;
        esac
    else
        stop_spinner
        printf '%s\n' "$output_line"
    fi
done
exec {remote_fd}<&-

if wait "$remote_pid"; then
    :
else
    remote_status=$?
    exit "$remote_status"
fi

if (( completed_steps != stage_total )); then
    current_stage="Проверка полноты этапов развёртывания"
    echo "Получено этапов: $completed_steps из $stage_total; ожидалось $stage_total." >&2
    exit 1
fi

if (( local_target )); then
    echo "Локальный компьютер подтвердил успешный запуск MT Link."
else
    echo "Удалённый сервер подтвердил успешный запуск MT Link."
fi
