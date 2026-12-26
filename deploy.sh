#!/usr/bin/env bash
set -Eeuo pipefail

start_time=$SECONDS
repo_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
log_dir="$repo_dir/logs"
mkdir -p "$log_dir"
umask 077
deploy_log="$log_dir/deploy-$(date -u +%Y%m%dT%H%M%SZ)-$$.log"
exec > >(tee -a "$deploy_log") 2>&1

stage_number=0
stage_total=5
current_stage="Подготовка"
last_completed_stage="—"
commit_sha="—"
image_tag="—"
deploy_branch="—"
deploy_server="—"
registry="—"
cancelled=0
adapter_test_container=""

cleanup() {
    if [[ -n "$adapter_test_container" ]]; then
        docker rm -f "$adapter_test_container" >/dev/null 2>&1 || true
    fi
}

finish_deploy() {
    local exit_code=$?
    trap - EXIT
    cleanup
    local elapsed=$((SECONDS - start_time))
    echo
    echo "============================================================"
    if (( cancelled )); then
        echo "DEPLOYMENT CANCELLED"
    elif (( exit_code == 0 )); then
        echo "DEPLOYMENT SUCCESSFUL"
        echo "Этапы: 5/5 завершены успешно."
        echo "Ветка: $deploy_branch"
        echo "Commit: $commit_sha"
        echo "Сервер: $deploy_server"
        echo "Образы: $registry (tag $image_tag)"
    else
        echo "DEPLOYMENT FAILED"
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

run_stage() {
    local label="$1"
    shift
    local started=$SECONDS
    local status=0
    stage_number=$((stage_number + 1))
    current_stage="$label"
    printf '\n[%d/%d] %s\n' "$stage_number" "$stage_total" "$label"
    if "$@"; then
        last_completed_stage="$label"
        printf '[%d/%d] OK — %s (%d сек.)\n' \
            "$stage_number" "$stage_total" "$label" "$((SECONDS - started))"
    else
        status=$?
        printf '[%d/%d] FAIL — %s (код %d)\n' \
            "$stage_number" "$stage_total" "$label" "$status" >&2
        return "$status"
    fi
}

if (( $# > 2 )); then
    echo "Использование: $0 [ветка] [сервер]" >&2
    exit 2
fi

deploy_branch="${1:-${MTLINK_DEPLOY_BRANCH:-main}}"
deploy_server="${2:-${MTLINK_DEPLOY_SERVER:-park}}"
remote_dir="${MTLINK_REMOTE_DIR:-}"
registry="${MTLINK_REGISTRY:-ghcr.io/ogsvnv}"

if [[ -t 0 ]]; then
    read -r -p "Ветка для деплоя [$deploy_branch]: " input_branch || true
    deploy_branch="${input_branch:-$deploy_branch}"
    read -r -p "Сервер для деплоя [$deploy_server]: " input_server || true
    deploy_server="${input_server:-$deploy_server}"
fi

git check-ref-format --branch "$deploy_branch" >/dev/null || {
    echo "Некорректное имя ветки: $deploy_branch" >&2
    exit 2
}
[[ "$deploy_server" =~ ^[A-Za-z0-9][A-Za-z0-9._@-]*$ ]] || {
    echo "Некорректное имя сервера: $deploy_server" >&2
    exit 2
}

for command in git docker bash hostname curl; do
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
cd -- "$repo_dir"
current_branch="$(git -C "$repo_dir" branch --show-current)"
[[ "$current_branch" == "$deploy_branch" ]] || {
    echo "Текущая ветка — $current_branch, выбрана — $deploy_branch. Переключитесь вручную." >&2
    exit 1
}
[[ -f "$repo_dir/.env" && ! -L "$repo_dir/.env" ]] || {
    echo "В корне проекта должен находиться обычный файл .env." >&2
    exit 1
}
if [[ -n "${MTLINK_REGISTRY:-}" ]]; then
    registry="$MTLINK_REGISTRY"
else
    registry="$(sed -n 's/^[[:space:]]*MTLINK_REGISTRY[[:space:]]*=[[:space:]]*//p' "$repo_dir/.env" | tail -n 1)"
    registry="${registry#\"}"
    registry="${registry%\"}"
    registry="${registry#\'}"
    registry="${registry%\'}"
    registry="${registry:-ghcr.io/ogsvnv}"
fi
registry="${registry%/}"
[[ "$registry" =~ ^[a-zA-Z0-9][a-zA-Z0-9./:_-]*$ ]] || {
    echo "Некорректный адрес container registry: $registry" >&2
    exit 2
}
if [[ -n "$(git -C "$repo_dir" status --porcelain --untracked-files=normal)" ]]; then
    echo "Рабочее дерево содержит изменения. Сохраните или закоммитьте их перед деплоем." >&2
    git -C "$repo_dir" status --short >&2
    exit 1
fi

origin_url="$(git -C "$repo_dir" remote get-url origin)"
case "$origin_url" in
    https://github.com/ogsvnv/mtlink|https://github.com/ogsvnv/mtlink.git|git@github.com:ogsvnv/mtlink|git@github.com:ogsvnv/mtlink.git|ssh://git@github.com/ogsvnv/mtlink.git) ;;
    *)
        echo "origin указывает не на ogsvnv/mtlink: $origin_url" >&2
        exit 1
        ;;
esac

git -C "$repo_dir" fetch --no-tags origin \
    "+refs/heads/$deploy_branch:refs/remotes/origin/$deploy_branch"
commit_sha="$(git -C "$repo_dir" rev-parse HEAD)"
remote_branch_sha="$(git -C "$repo_dir" rev-parse "refs/remotes/origin/$deploy_branch")"
[[ "$commit_sha" == "$remote_branch_sha" ]] || {
    echo "Локальный commit отличается от origin/$deploy_branch. Сначала синхронизируйте Git." >&2
    exit 1
}

image_tag="${MTLINK_IMAGE_TAG:-${commit_sha:0:12}}"
[[ "$image_tag" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$ ]] || {
    echo "Некорректный Docker image tag: $image_tag" >&2
    exit 2
}

docker info >/dev/null
docker compose version >/dev/null
export MTLINK_REGISTRY="$registry"
export MTLINK_IMAGE_TAG="$image_tag"
docker compose -f "$repo_dir/compose.yaml" config --quiet
docker compose -f "$repo_dir/compose.yaml" -f "$repo_dir/compose.deploy.yaml" config --quiet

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

if [[ -z "$remote_dir" ]]; then
    if (( local_target )); then
        remote_dir="$repo_dir"
    else
        remote_dir="./mtlink"
    fi
fi

if [[ -t 0 ]]; then
    confirmation=""
    read -r -p "Опубликовать $image_tag и развернуть на $deploy_server? [y/N]: " confirmation || true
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

build_containers() {
    docker compose -f "$repo_dir/compose.yaml" build backend frontend mt5-adapter strategy-runner advisor-sandbox
}

test_backend_container() {
    docker compose -f "$repo_dir/compose.yaml" -f "$repo_dir/compose.deploy.yaml" run --rm --no-deps \
        -e DB_ENGINE=django.db.backends.sqlite3 \
        -e SQLITE_NAME=:memory: \
        backend sh -c \
        "python manage.py check && python manage.py makemigrations --check --dry-run && python manage.py test"
}

test_frontend_container() {
    docker compose -f "$repo_dir/compose.yaml" -f "$repo_dir/compose.deploy.yaml" run --rm --no-deps \
        frontend sh -c "npm run check && npm run build"
}

test_adapter_container() {
    local image="$registry/mtlink-mt5-adapter:$image_tag"
    local container_name="mtlink-adapter-test-$$"
    local port=""

    adapter_test_container="$(docker run --env-file "$repo_dir/.env" \
        -e MT5_ADAPTER_ADDR=:8081 \
        --name "$container_name" \
        --publish 127.0.0.1::8081 \
        --detach "$image")"
    port="$(docker port "$adapter_test_container" 8081/tcp | awk -F: 'NF { print $NF; exit }')"
    [[ -n "$port" ]] || {
        docker logs "$adapter_test_container" >&2 || true
        return 1
    }

    for ((attempt = 1; attempt <= 20; attempt++)); do
        if curl --fail --silent --max-time 3 "http://127.0.0.1:$port/healthz" >/dev/null; then
            docker rm -f "$adapter_test_container" >/dev/null
            adapter_test_container=""
            echo "MT5 Adapter health: OK"
            return 0
        fi
        sleep 1
    done

    docker logs "$adapter_test_container" >&2 || true
    return 1
}

test_runner_container() {
    docker compose -f "$repo_dir/compose.yaml" -f "$repo_dir/compose.deploy.yaml" run --rm --no-deps \
        strategy-runner python -m unittest discover -s tests -v
}

test_sandbox_network_isolation() {
    docker run --rm --network none --read-only \
        --tmpfs /tmp:rw,noexec,nosuid,nodev,size=16m \
        --cap-drop ALL --security-opt no-new-privileges \
        --pids-limit 64 --memory 128m --memory-swap 128m --cpus 0.5 \
        --user 10001:10001 --entrypoint python \
        "$registry/mtlink-advisor-sandbox:$image_tag" \
        -c 'import socket; s=socket.socket(); s.settimeout(1); raise SystemExit(1 if s.connect_ex(("1.1.1.1", 80)) == 0 else 0)'
}

test_containers() {
    test_backend_container || return $?
    test_frontend_container || return $?
    test_adapter_container || return $?
    test_runner_container || return $?
    test_sandbox_network_isolation || return $?
}

push_containers() {
    docker compose -f "$repo_dir/compose.yaml" push backend frontend mt5-adapter strategy-runner advisor-sandbox
}

run_stage "1. Сборка контейнеров" build_containers
run_stage "2. Тестирование контейнеров" test_containers
run_stage "3. Отправка push" push_containers

echo "Каталог развёртывания: $remote_dir"

if (( local_target )); then
    deployment_command=(bash -s -- "$deploy_branch" "$remote_dir" "$image_tag" "$registry" "$commit_sha")
    echo "Сервер: локальный компьютер $local_hostname"
else
    command -v ssh >/dev/null || {
        echo "Не найдена команда: ssh" >&2
        exit 1
    }
    printf -v remote_command 'bash -s -- %q %q %q %q %q' \
        "$deploy_branch" "$remote_dir" "$image_tag" "$registry" "$commit_sha"
    deployment_command=(
        ssh -T -o BatchMode=yes -o ConnectTimeout=10
        -o ServerAliveInterval=15 -o ServerAliveCountMax=2
        "$deploy_server" "$remote_command"
    )
    echo "Сервер: SSH $deploy_server"
fi

remote_script=$(cat <<'REMOTE'
set -Eeuo pipefail

branch="$1"
remote_dir_input="$2"
image_tag="$3"
registry="$4"
expected_sha="$5"
stage_number=3
stage_total=5
current_stage="4. Получение контейнеров"
last_completed_stage="3. Отправка push"

run_stage() {
    local label="$1"
    shift
    local started=$SECONDS
    local status=0
    stage_number=$((stage_number + 1))
    current_stage="$label"
    printf '\n[%d/%d] %s\n' "$stage_number" "$stage_total" "$label"
    if "$@"; then
        last_completed_stage="$label"
        printf '[%d/%d] OK — %s (%d сек.)\n' \
            "$stage_number" "$stage_total" "$label" "$((SECONDS - started))"
    else
        status=$?
        printf '[%d/%d] FAIL — %s (код %d)\n' \
            "$stage_number" "$stage_total" "$label" "$status" >&2
        return "$status"
    fi
}

on_error() {
    local status=$?
    trap - ERR
    echo "Ошибка на этапе: $current_stage (код $status)." >&2
    echo "Последний успешный этап: $last_completed_stage." >&2
    docker compose -f compose.yaml -f compose.deploy.yaml ps --all >&2 || true
    exit "$status"
}
trap on_error ERR

resolve_remote_dir() {
    case "$1" in
        "~") printf '%s\n' "$HOME" ;;
        "~/"*) printf '%s/%s\n' "$HOME" "${1:2}" ;;
        "./"*)
            local relative_path="${1#./}"
            case "$relative_path" in
                ""|"."|".."|"../"*|*/".."|*/"../"*)
                    echo "Относительный путь должен оставаться внутри домашнего каталога." >&2
                    return 2
                    ;;
            esac
            printf '%s/%s\n' "$HOME" "$relative_path"
            ;;
        /*) printf '%s\n' "$1" ;;
        *)
            echo "Каталог должен быть абсолютным путём, начинаться с ~/ или ./." >&2
            return 2
            ;;
    esac
}

fetch_containers() {
    remote_dir="$(resolve_remote_dir "$remote_dir_input")" || return $?
    [[ -d "$remote_dir" ]] || {
        echo "Каталог проекта не найден: $remote_dir" >&2
        return 1
    }
    cd -- "$remote_dir" || return $?
    [[ -f .env && ! -L .env ]] || {
        echo "На сервере отсутствует обычный файл .env." >&2
        return 1
    }
    for command in git docker curl flock; do
        command -v "$command" >/dev/null || {
            echo "На сервере не найдена команда: $command" >&2
            return 1
        }
    done

    origin_url="$(git remote get-url origin)" || return $?
    case "$origin_url" in
        https://github.com/ogsvnv/mtlink|https://github.com/ogsvnv/mtlink.git|git@github.com:ogsvnv/mtlink|git@github.com:ogsvnv/mtlink.git|ssh://git@github.com/ogsvnv/mtlink.git) ;;
        *)
            echo "origin на сервере указывает не на ogsvnv/mtlink: $origin_url" >&2
            return 1
            ;;
    esac
    if [[ -n "$(git status --porcelain --untracked-files=normal)" ]]; then
        echo "Рабочая копия на сервере содержит изменения; автоматический сброс запрещён." >&2
        git status --short >&2
        return 1
    fi

    git_dir="$(git rev-parse --absolute-git-dir)" || return $?
    exec 9>"$git_dir/mtlink-deploy.lock" || return $?
    flock -n 9 || {
        echo "На сервере уже выполняется деплой MT Link." >&2
        return 1
    }

    git fetch --no-tags origin "+refs/heads/$branch:refs/remotes/origin/$branch" || return $?
    if git show-ref --verify --quiet "refs/heads/$branch"; then
        git merge-base --is-ancestor "refs/heads/$branch" "refs/remotes/origin/$branch" || {
            echo "Локальная ветка $branch на сервере разошлась с origin." >&2
            return 1
        }
        git switch "$branch" || return $?
    else
        git switch --track --create "$branch" "origin/$branch" || return $?
    fi
    echo "Обновление серверной копии выбранной ветки: $branch"
    git pull --no-tags --no-rebase --ff-only origin "$branch" || return $?

    [[ "$(git branch --show-current)" == "$branch" ]] || {
        echo "На сервере активна не выбранная ветка $branch." >&2
        return 1
    }
    actual_sha="$(git rev-parse HEAD)" || return $?
    [[ "$actual_sha" == "$expected_sha" ]] || {
        echo "Код на сервере ($actual_sha) не совпадает с образом ($expected_sha)." >&2
        return 1
    }

    export MTLINK_REGISTRY="$registry"
    export MTLINK_IMAGE_TAG="$image_tag"
    compose=(docker compose -f compose.yaml -f compose.deploy.yaml)
    docker info >/dev/null || return $?
    "${compose[@]}" config --quiet || return $?
    "${compose[@]}" pull backend frontend mt5-adapter strategy-runner advisor-sandbox
}

wait_for_http() {
    local url="$1"
    local attempts="$2"
    for ((attempt = 1; attempt <= attempts; attempt++)); do
        if curl --fail --silent --max-time 5 "$url" >/dev/null 2>&1; then
            echo "HTTP OK: $url"
            return 0
        fi
        sleep 2
    done
    echo "Сервис не ответил: $url" >&2
    return 1
}

start_containers() {
    "${compose[@]}" up -d --no-build --remove-orphans --wait --wait-timeout 180 || return $?
    wait_for_http "http://127.0.0.1:8000/api/v1/ready/" 45 || return $?
    wait_for_http "http://127.0.0.1:5173/" 30 || return $?
    "${compose[@]}" ps --all || return $?
    echo "Запущена версия $image_tag ($expected_sha)."
}

run_stage "4. Получение контейнеров" fetch_containers
run_stage "5. Запуск на сервере" start_containers
REMOTE
)
remote_script="${remote_script}"

current_stage="4. Получение контейнеров / 5. Запуск на сервере"
printf '%s\n' "$remote_script" | "${deployment_command[@]}"
stage_number=5
last_completed_stage="5. Запуск на сервере"
