#!/usr/bin/env bash
# =============================================================================
# Football Video Analysis - Local Dev One-Click Management Script
# Usage: ./manage.sh <command>
# Commands:
#   start    - Start all services (redis → backend → worker → frontend)
#   stop     - Gracefully stop all services (cancel running tasks first)
#   restart  - Stop then start
#   status   - Show status of all services
#   logs     - Tail logs of all services (use Ctrl+C to exit)
#   logs-<svc> - Tail logs of a specific service (backend|worker|frontend)
# =============================================================================

set -euo pipefail

# ---- Paths & Config ----
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RUN_DIR="${SCRIPT_DIR}/.run"
LOG_DIR="${RUN_DIR}/logs"
PID_DIR="${RUN_DIR}/pids"

BACKEND_DIR="${SCRIPT_DIR}/backend"
FRONTEND_DIR="${SCRIPT_DIR}/frontend"
VENV_DIR="${BACKEND_DIR}/.venv"
VENV_PY="${VENV_DIR}/bin/python"
VENV_UVICORN="${VENV_DIR}/bin/uvicorn"
VENV_CELERY="${VENV_DIR}/bin/celery"

BACKEND_PORT=8000
FRONTEND_PORT=5173
REDIS_PORT=6379
API_BASE="http://localhost:${BACKEND_PORT}"
HEALTH_URL="${API_BASE}/health/live"
TASKS_URL="${API_BASE}/api/v1/tasks"
CANCEL_URL="${API_BASE}/api/v1/tasks"

BACKEND_PID_FILE="${PID_DIR}/backend.pid"
WORKER_PID_FILE="${PID_DIR}/worker.pid"
FRONTEND_PID_FILE="${PID_DIR}/frontend.pid"
REDIS_PID_FILE="${PID_DIR}/redis.pid"

BACKEND_LOG="${LOG_DIR}/backend.log"
WORKER_LOG="${LOG_DIR}/worker.log"
FRONTEND_LOG="${LOG_DIR}/frontend.log"
REDIS_LOG="${LOG_DIR}/redis.log"

# Terminal states for tasks
TERMINAL_STATES=("SUCCEEDED" "PARTIAL_FAILED" "FAILED" "CANCELLED")
CANCEL_WAIT_TIMEOUT=120  # seconds to wait for graceful cancel

# ---- Colors ----
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m'

# ---- Helpers ----
log_info()  { echo -e "${GREEN}[INFO]${NC}  $*"; }
log_warn()  { echo -e "${YELLOW}[WARN]${NC}  $*"; }
log_error() { echo -e "${RED}[ERROR]${NC} $*"; }
log_step()  { echo -e "${BLUE}[STEP]${NC}  $*"; }

ensure_dirs() {
    mkdir -p "${RUN_DIR}" "${LOG_DIR}" "${PID_DIR}"
}

pid_is_running() {
    local pid_file="$1"
    if [[ -f "${pid_file}" ]]; then
        local pid
        pid=$(cat "${pid_file}")
        if kill -0 "${pid}" 2>/dev/null; then
            return 0
        fi
    fi
    return 1
}

wait_for_port() {
    local port="$1"
    local timeout="${2:-30}"
    local elapsed=0
    while (( elapsed < timeout )); do
        if lsof -i ":${port}" -sTCP:LISTEN >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
        ((elapsed++))
    done
    return 1
}

wait_for_http() {
    local url="$1"
    local timeout="${2:-60}"
    local elapsed=0
    while (( elapsed < timeout )); do
        if curl -sf "${url}" >/dev/null 2>&1; then
            return 0
        fi
        sleep 2
        ((elapsed+=2))
    done
    return 1
}

check_dependencies() {
    local missing=0
    if ! command -v node >/dev/null 2>&1; then
        log_error "Node.js is not installed. Install with: brew install node"
        missing=1
    fi
    if ! command -v npm >/dev/null 2>&1; then
        log_error "npm is not installed."
        missing=1
    fi
    if ! command -v redis-server >/dev/null 2>&1; then
        log_error "Redis is not installed. Install with: brew install redis"
        missing=1
    fi
    if ! command -v redis-cli >/dev/null 2>&1; then
        log_error "redis-cli is not installed."
        missing=1
    fi
    if ! command -v ffmpeg >/dev/null 2>&1; then
        log_error "FFmpeg is not installed. Install with: brew install ffmpeg"
        missing=1
    fi
    if ! command -v curl >/dev/null 2>&1; then
        log_error "curl is not installed."
        missing=1
    fi
    if [[ ! -f "${VENV_PY}" ]]; then
        log_error "Python virtualenv not found at ${VENV_DIR}"
        log_error "Run: cd backend && python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
        missing=1
    fi
    if [[ ! -d "${FRONTEND_DIR}/node_modules" ]]; then
        log_error "Frontend dependencies not installed."
        log_error "Run: cd frontend && npm install"
        missing=1
    fi
    if [[ ! -f "${SCRIPT_DIR}/.env" ]]; then
        log_error ".env file not found. Copy .env.example to .env and fill in credentials."
        missing=1
    fi
    if (( missing )); then
        return 1
    fi
    return 0
}

# ---- Redis Management ----
redis_is_running() {
    redis-cli ping >/dev/null 2>&1
}

redis_was_started_by_script() {
    pid_is_running "${REDIS_PID_FILE}"
}

start_redis() {
    if redis_is_running; then
        log_info "Redis is already running on port ${REDIS_PORT}."
        return 0
    fi
    log_step "Starting Redis..."
    redis-server --appendonly yes --daemonize yes \
        --logfile "${REDIS_LOG}" \
        --pidfile "${REDIS_PID_FILE}"
    sleep 1
    if redis_is_running; then
        log_info "Redis started (PID $(cat "${REDIS_PID_FILE}"))."
    else
        log_error "Failed to start Redis. Check ${REDIS_LOG}"
        return 1
    fi
}

stop_redis() {
    if redis_was_started_by_script; then
        log_step "Stopping Redis (started by this script)..."
        redis-cli shutdown nosave >/dev/null 2>&1 || true
        rm -f "${REDIS_PID_FILE}"
        log_info "Redis stopped."
    elif redis_is_running; then
        log_info "Redis is running but not started by this script (e.g. brew services). Leaving it running."
    fi
}

# ---- Backend ----
start_backend() {
    if pid_is_running "${BACKEND_PID_FILE}"; then
        log_info "Backend is already running (PID $(cat "${BACKEND_PID_FILE}"))."
        return 0
    fi
    if lsof -i ":${BACKEND_PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
        log_warn "Port ${BACKEND_PORT} is already in use. Backend may already be running."
        return 0
    fi
    log_step "Starting Backend API..."
    cd "${BACKEND_DIR}"
    REDIS_URL=redis://localhost:${REDIS_PORT}/0 \
    DATABASE_URL=sqlite:///./app.db \
    nohup "${VENV_UVICORN}" app.main:app --host 0.0.0.0 --port "${BACKEND_PORT}" \
        > "${BACKEND_LOG}" 2>&1 &
    local pid=$!
    echo "${pid}" > "${BACKEND_PID_FILE}"
    disown "${pid}" 2>/dev/null || true

    log_info "Backend starting (PID ${pid}), waiting for health check..."
    if wait_for_http "${HEALTH_URL}" 60; then
        log_info "Backend is ready at ${API_BASE}."
    else
        log_error "Backend failed to start within 60s. Check ${BACKEND_LOG}"
        return 1
    fi
}

stop_backend() {
    if pid_is_running "${BACKEND_PID_FILE}"; then
        local pid
        pid=$(cat "${BACKEND_PID_FILE}")
        log_step "Stopping Backend API (PID ${pid})..."
        kill "${pid}" 2>/dev/null || true
        local waited=0
        while kill -0 "${pid}" 2>/dev/null && (( waited < 15 )); do
            sleep 1
            ((waited++))
        done
        if kill -0 "${pid}" 2>/dev/null; then
            log_warn "Backend did not exit gracefully, force killing..."
            kill -9 "${pid}" 2>/dev/null || true
        fi
        rm -f "${BACKEND_PID_FILE}"
        log_info "Backend stopped."
    elif lsof -i ":${BACKEND_PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
        log_warn "Port ${BACKEND_PORT} is in use but PID file not found. Cleaning up..."
        local pid
        pid=$(lsof -ti ":${BACKEND_PORT}" -sTCP:LISTEN | head -1)
        if [[ -n "${pid}" ]]; then
            kill "${pid}" 2>/dev/null || true
            sleep 2
            kill -9 "${pid}" 2>/dev/null || true
        fi
    else
        log_info "Backend is not running."
    fi
}

# ---- Worker ----
start_worker() {
    if pid_is_running "${WORKER_PID_FILE}"; then
        log_info "Celery Worker is already running (PID $(cat "${WORKER_PID_FILE}"))."
        return 0
    fi
    log_step "Starting Celery Worker..."
    cd "${BACKEND_DIR}"
    REDIS_URL=redis://localhost:${REDIS_PORT}/0 \
    DATABASE_URL=sqlite:///./app.db \
    CELERY_BROKER_URL=redis://localhost:${REDIS_PORT}/0 \
    CELERY_RESULT_BACKEND=redis://localhost:${REDIS_PORT}/1 \
    nohup "${VENV_CELERY}" -A app.tasks.celery_app worker \
        --loglevel=info --concurrency=2 \
        > "${WORKER_LOG}" 2>&1 &
    local pid=$!
    echo "${pid}" > "${WORKER_PID_FILE}"
    disown "${pid}" 2>/dev/null || true
    sleep 3
    if kill -0 "${pid}" 2>/dev/null; then
        log_info "Celery Worker started (PID ${pid})."
    else
        log_error "Celery Worker failed to start. Check ${WORKER_LOG}"
        return 1
    fi
}

stop_worker() {
    if pid_is_running "${WORKER_PID_FILE}"; then
        local pid
        pid=$(cat "${WORKER_PID_FILE}")
        log_step "Stopping Celery Worker (PID ${pid})..."
        # Send SIGTERM first for warm shutdown (Celery handles this gracefully)
        kill -TERM "${pid}" 2>/dev/null || true
        local waited=0
        while kill -0 "${pid}" 2>/dev/null && (( waited < 30 )); do
            sleep 1
            ((waited++))
        done
        if kill -0 "${pid}" 2>/dev/null; then
            log_warn "Worker did not exit gracefully, force killing..."
            kill -9 "${pid}" 2>/dev/null || true
        fi
        rm -f "${WORKER_PID_FILE}"
        log_info "Celery Worker stopped."
    else
        # Try to find and kill any celery processes owned by this project
        local celery_pids
        celery_pids=$(ps aux | grep "[c]elery -A app.tasks.celery_app" | awk '{print $2}' || true)
        if [[ -n "${celery_pids}" ]]; then
            log_warn "Found orphan celery processes, cleaning up..."
            echo "${celery_pids}" | xargs kill -TERM 2>/dev/null || true
            sleep 3
            echo "${celery_pids}" | xargs kill -9 2>/dev/null || true
        else
            log_info "Celery Worker is not running."
        fi
    fi
}

# ---- Frontend ----
start_frontend() {
    if pid_is_running "${FRONTEND_PID_FILE}"; then
        log_info "Frontend is already running (PID $(cat "${FRONTEND_PID_FILE}"))."
        return 0
    fi
    if lsof -i ":${FRONTEND_PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
        log_warn "Port ${FRONTEND_PORT} is already in use. Frontend may already be running."
        return 0
    fi
    log_step "Starting Frontend dev server..."
    cd "${FRONTEND_DIR}"
    nohup npm run dev > "${FRONTEND_LOG}" 2>&1 &
    local pid=$!
    echo "${pid}" > "${FRONTEND_PID_FILE}"
    disown "${pid}" 2>/dev/null || true

    log_info "Frontend starting (PID ${pid}), waiting for port ${FRONTEND_PORT}..."
    if wait_for_port "${FRONTEND_PORT}" 30; then
        log_info "Frontend is ready at http://localhost:${FRONTEND_PORT}."
    else
        log_error "Frontend failed to start within 30s. Check ${FRONTEND_LOG}"
        return 1
    fi
}

stop_frontend() {
    if pid_is_running "${FRONTEND_PID_FILE}"; then
        local pid
        pid=$(cat "${FRONTEND_PID_FILE}")
        log_step "Stopping Frontend (PID ${pid})..."
        # Kill the entire process group for npm/vite
        kill -- "-${pid}" 2>/dev/null || kill "${pid}" 2>/dev/null || true
        local waited=0
        while kill -0 "${pid}" 2>/dev/null && (( waited < 10 )); do
            sleep 1
            ((waited++))
        done
        if kill -0 "${pid}" 2>/dev/null; then
            kill -9 "${pid}" 2>/dev/null || true
        fi
        rm -f "${FRONTEND_PID_FILE}"
        log_info "Frontend stopped."
    elif lsof -i ":${FRONTEND_PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
        log_warn "Port ${FRONTEND_PORT} is in use but PID file not found. Cleaning up..."
        local pids
        pids=$(lsof -ti ":${FRONTEND_PORT}" -sTCP:LISTEN || true)
        if [[ -n "${pids}" ]]; then
            echo "${pids}" | xargs kill 2>/dev/null || true
            sleep 2
            echo "${pids}" | xargs kill -9 2>/dev/null || true
        fi
    else
        log_info "Frontend is not running."
    fi
}

# ---- Graceful Task Cancellation ----
cancel_running_tasks() {
    if ! curl -sf "${HEALTH_URL}" >/dev/null 2>&1; then
        log_warn "Backend is not healthy, cannot query running tasks."
        return 0
    fi

    log_step "Checking for active tasks..."

    # Collect non-terminal tasks across all pages
    local all_active_ids=()
    local page=1
    while true; do
        local resp
        resp=$(curl -sf "${TASKS_URL}?page=${page}&page_size=100" 2>/dev/null) || break
        local items
        items=$(echo "${resp}" | "${VENV_PY}" -c "
import sys, json
data = json.load(sys.stdin)
for t in data.get('items', []):
    s = t.get('status', '')
    if s not in ['SUCCEEDED', 'PARTIAL_FAILED', 'FAILED', 'CANCELLED']:
        print(t['id'])
print('---TOTAL---', data.get('total', 0))
" 2>/dev/null) || break

        local total=0
        while IFS= read -r line; do
            if [[ "${line}" == ---TOTAL---* ]]; then
                total="${line#---TOTAL--- }"
            elif [[ -n "${line}" ]]; then
                all_active_ids+=("${line}")
            fi
        done <<< "${items}"

        # Check if we've seen all items
        local total_pages=$(( (total + 99) / 100 ))
        if (( page >= total_pages )); then
            break
        fi
        ((page++))
    done

    if (( ${#all_active_ids[@]} == 0 )); then
        log_info "No active tasks. Safe to stop."
        return 0
    fi

    log_warn "Found ${#all_active_ids[@]} active task(s). Requesting cancellation..."

    # Cancel each active task
    for tid in "${all_active_ids[@]}"; do
        log_info "  Cancelling task ${tid:0:8}..."
        curl -sf -X POST "${CANCEL_URL}/${tid}/cancel" >/dev/null 2>&1 || true
    done

    # Wait for all tasks to reach terminal state
    log_step "Waiting for tasks to finish cancelling (timeout: ${CANCEL_WAIT_TIMEOUT}s)..."
    local elapsed=0
    while (( elapsed < CANCEL_WAIT_TIMEOUT )); do
        local remaining=0
        for tid in "${all_active_ids[@]}"; do
            local task_resp
            task_resp=$(curl -sf "${CANCEL_URL}/${tid}" 2>/dev/null) || { remaining=$((remaining+1)); continue; }
            local status
            status=$(echo "${task_resp}" | "${VENV_PY}" -c "import sys,json; print(json.load(sys.stdin).get('status',''))" 2>/dev/null) || true
            local is_terminal=0
            for ts in "${TERMINAL_STATES[@]}"; do
                if [[ "${status}" == "${ts}" ]]; then
                    is_terminal=1
                    break
                fi
            done
            if (( ! is_terminal )); then
                remaining=$((remaining+1))
            fi
        done
        if (( remaining == 0 )); then
            log_info "All tasks cancelled successfully."
            return 0
        fi
        printf "  %ds elapsed, %d task(s) still active...\r" "${elapsed}" "${remaining}"
        sleep 3
        ((elapsed+=3))
    done
    echo ""
    log_warn "Timeout reached. ${remaining} task(s) still active. They will be terminated."
    log_warn "On next start, recovery mechanism will re-enqueue stuck tasks."
}

# ---- Commands ----
cmd_start() {
    ensure_dirs
    log_info "========================================="
    log_info " Football Video Analysis - Starting..."
    log_info "========================================="

    if ! check_dependencies; then
        log_error "Missing dependencies. Please install them first."
        exit 1
    fi

    # Initialize DB if needed
    if [[ ! -f "${BACKEND_DIR}/app.db" ]]; then
        log_step "Initializing database..."
        cd "${BACKEND_DIR}"
        DATABASE_URL=sqlite:///./app.db REDIS_URL=redis://localhost:${REDIS_PORT}/0 \
            "${VENV_PY}" -c "from app.db.session import init_db; init_db()" || {
            log_error "Database initialization failed."
            exit 1
        }
        log_info "Database initialized."
    fi

    start_redis
    start_backend
    start_worker
    start_frontend

    echo ""
    log_info "========================================="
    log_info " All services started!"
    log_info "   Frontend:  http://localhost:${FRONTEND_PORT}"
    log_info "   Backend:   ${API_BASE}"
    log_info "   API Docs:  ${API_BASE}/docs"
    log_info "   Logs:      ${LOG_DIR}/"
    log_info "========================================="
}

cmd_stop() {
    ensure_dirs
    log_info "========================================="
    log_info " Football Video Analysis - Stopping..."
    log_info "========================================="

    # Step 1: Cancel running tasks (only if backend is healthy)
    cancel_running_tasks

    # Step 2: Stop services in reverse order
    stop_frontend
    stop_worker
    stop_backend
    stop_redis

    echo ""
    log_info "========================================="
    log_info " All services stopped."
    log_info "========================================="
}

cmd_restart() {
    cmd_stop
    sleep 2
    cmd_start
}

cmd_status() {
    echo ""
    echo -e "${CYAN}=== Service Status ===${NC}"
    echo ""

    # Redis
    if redis_is_running; then
        if redis_was_started_by_script; then
            echo -e "  Redis:       ${GREEN}RUNNING${NC} (PID $(cat "${REDIS_PID_FILE}"), port ${REDIS_PORT}, managed by script)"
        else
            echo -e "  Redis:       ${GREEN}RUNNING${NC} (port ${REDIS_PORT}, external)"
        fi
    else
        echo -e "  Redis:       ${RED}STOPPED${NC}"
    fi

    # Backend
    if pid_is_running "${BACKEND_PID_FILE}"; then
        local pid
        pid=$(cat "${BACKEND_PID_FILE}")
        if curl -sf "${HEALTH_URL}" >/dev/null 2>&1; then
            echo -e "  Backend API: ${GREEN}RUNNING${NC} (PID ${pid}, port ${BACKEND_PORT})"
        else
            echo -e "  Backend API: ${YELLOW}STARTING${NC} (PID ${pid}, port ${BACKEND_PORT})"
        fi
    elif lsof -i ":${BACKEND_PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
        echo -e "  Backend API: ${YELLOW}RUNNING${NC} (port ${BACKEND_PORT}, no PID file)"
    else
        echo -e "  Backend API: ${RED}STOPPED${NC}"
    fi

    # Worker
    if pid_is_running "${WORKER_PID_FILE}"; then
        echo -e "  Worker:      ${GREEN}RUNNING${NC} (PID $(cat "${WORKER_PID_FILE}"))"
    else
        local celery_pids
        celery_pids=$(ps aux | grep "[c]elery -A app.tasks.celery_app" | awk '{print $2}' || true)
        if [[ -n "${celery_pids}" ]]; then
            echo -e "  Worker:      ${YELLOW}RUNNING${NC} (PID ${celery_pids//$'\n'/, }, no PID file)"
        else
            echo -e "  Worker:      ${RED}STOPPED${NC}"
        fi
    fi

    # Frontend
    if pid_is_running "${FRONTEND_PID_FILE}"; then
        echo -e "  Frontend:    ${GREEN}RUNNING${NC} (PID $(cat "${FRONTEND_PID_FILE}"), port ${FRONTEND_PORT})"
    elif lsof -i ":${FRONTEND_PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
        echo -e "  Frontend:    ${YELLOW}RUNNING${NC} (port ${FRONTEND_PORT}, no PID file)"
    else
        echo -e "  Frontend:    ${RED}STOPPED${NC}"
    fi

    echo ""

    # Active tasks
    if curl -sf "${HEALTH_URL}" >/dev/null 2>&1; then
        local active_count=0
        local page=1
        while true; do
            local resp
            resp=$(curl -sf "${TASKS_URL}?page=${page}&page_size=100" 2>/dev/null) || break
            local page_active
            page_active=$(echo "${resp}" | "${VENV_PY}" -c "
import sys, json
data = json.load(sys.stdin)
count = 0
for t in data.get('items', []):
    if t.get('status') not in ['SUCCEEDED', 'PARTIAL_FAILED', 'FAILED', 'CANCELLED']:
        count += 1
print(count)
print(data.get('total', 0))
" 2>/dev/null) || break
            local pc total_p
            pc=$(echo "${page_active}" | head -1)
            total_p=$(echo "${page_active}" | tail -1)
            active_count=$((active_count + pc))
            local tp=$(( (total_p + 99) / 100 ))
            if (( page >= tp )); then break; fi
            ((page++))
        done
        if (( active_count > 0 )); then
            echo -e "  ${YELLOW}Active tasks: ${active_count}${NC}"
        else
            echo -e "  Active tasks: 0"
        fi
    fi

    echo ""
    echo -e "  Logs directory: ${LOG_DIR}"
    echo ""
}

cmd_logs() {
    ensure_dirs
    if ! command -v tail >/dev/null 2>&1; then
        log_error "tail command not available."
        exit 1
    fi
    log_info "Tailing logs from ${LOG_DIR}/ (Ctrl+C to exit)..."
    echo ""
    tail -f "${BACKEND_LOG}" "${WORKER_LOG}" "${FRONTEND_LOG}" 2>/dev/null || {
        log_error "Some log files not found. Start services first."
    }
}

cmd_logs_service() {
    ensure_dirs
    local svc="$1"
    local log_file=""
    case "${svc}" in
        backend)  log_file="${BACKEND_LOG}" ;;
        worker)   log_file="${WORKER_LOG}" ;;
        frontend) log_file="${FRONTEND_LOG}" ;;
        redis)    log_file="${REDIS_LOG}" ;;
        *)
            log_error "Unknown service '${svc}'. Use: backend|worker|frontend|redis"
            exit 1
            ;;
    esac
    if [[ ! -f "${log_file}" ]]; then
        log_error "Log file not found: ${log_file}"
        exit 1
    fi
    log_info "Tailing ${svc} log (Ctrl+C to exit)..."
    tail -f "${log_file}"
}

# ---- Main ----
usage() {
    echo "Usage: $0 <command>"
    echo ""
    echo "Commands:"
    echo "  start       Start all services"
    echo "  stop        Gracefully stop all services (cancels running tasks first)"
    echo "  restart     Stop then start"
    echo "  status      Show status of all services and active tasks"
    echo "  logs        Tail logs of all services"
    echo "  logs-backend   Tail backend logs"
    echo "  logs-worker    Tail worker logs"
    echo "  logs-frontend  Tail frontend logs"
    echo "  logs-redis     Tail redis logs"
    echo ""
}

main() {
    local cmd="${1:-}"
    case "${cmd}" in
        start)   cmd_start ;;
        stop)    cmd_stop ;;
        restart) cmd_restart ;;
        status)  cmd_status ;;
        logs)    cmd_logs ;;
        logs-backend|logs-worker|logs-frontend|logs-redis)
            cmd_logs_service "${cmd#logs-}" ;;
        -h|--help|help|"")
            usage ;;
        *)
            log_error "Unknown command: ${cmd}"
            usage
            exit 1
            ;;
    esac
}

main "$@"
