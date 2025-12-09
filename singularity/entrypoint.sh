#!/bin/bash
# RePORTaLiN v2.0 Entrypoint Script
# Handles mode detection, initialization, and graceful shutdown

set -e

# ============================================================
# Configuration
# ============================================================

REPORTALIN_HOME="${REPORTALIN_HOME:-/app}"
REPORTALIN_MODE="${REPORTALIN_MODE:-user}"
REPORTALIN_PORT="${REPORTALIN_PORT:-8501}"
REPORTALIN_DATA_DIR="${REPORTALIN_DATA_DIR:-/app/data}"
REPORTALIN_CONFIG="${REPORTALIN_CONFIG:-/app/config/config.yaml}"
SESSION_DIR="/tmp/reportalin_sessions"
LOG_DIR="${REPORTALIN_HOME}/logs"

# PID file for cleanup
PID_FILE="${SESSION_DIR}/.streamlit.pid"

# ============================================================
# Logging Functions
# ============================================================

log_info() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [INFO] $1"
}

log_warn() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [WARN] $1" >&2
}

log_error() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [ERROR] $1" >&2
}

log_debug() {
    if [ "$REPORTALIN_MODE" = "debug" ]; then
        echo "[$(date '+%Y-%m-%d %H:%M:%S')] [DEBUG] $1"
    fi
}

# ============================================================
# Cleanup Functions (Nuclear Clean)
# ============================================================

cleanup() {
    local exit_code=$?
    log_info "Initiating cleanup (exit code: $exit_code)..."

    # Stop Streamlit process
    if [ -f "$PID_FILE" ]; then
        local pid=$(cat "$PID_FILE")
        if kill -0 "$pid" 2>/dev/null; then
            log_info "Stopping Streamlit process (PID: $pid)..."
            kill -TERM "$pid" 2>/dev/null || true
            sleep 2
            kill -KILL "$pid" 2>/dev/null || true
        fi
        rm -f "$PID_FILE"
    fi

    # Nuclear clean session data
    nuclear_clean

    log_info "Cleanup complete"
    exit $exit_code
}

nuclear_clean() {
    log_info "Executing nuclear clean on session data..."

    # Check if secure deletion is available
    if command -v shred &> /dev/null; then
        SECURE_DELETE="shred -u -z -n 3"
    else
        SECURE_DELETE="rm -f"
        log_warn "shred not available, using standard rm"
    fi

    # Clean session directory
    if [ -d "$SESSION_DIR" ]; then
        log_debug "Cleaning session directory: $SESSION_DIR"

        # Securely delete all session files
        find "$SESSION_DIR" -type f -name "*.json" -exec $SECURE_DELETE {} \; 2>/dev/null || true
        find "$SESSION_DIR" -type f -name "*.pkl" -exec $SECURE_DELETE {} \; 2>/dev/null || true
        find "$SESSION_DIR" -type f -name "*.csv" -exec $SECURE_DELETE {} \; 2>/dev/null || true
        find "$SESSION_DIR" -type f -name "*.xlsx" -exec $SECURE_DELETE {} \; 2>/dev/null || true
        find "$SESSION_DIR" -type f -name "*.png" -exec $SECURE_DELETE {} \; 2>/dev/null || true
        find "$SESSION_DIR" -type f -name "*.pdf" -exec $SECURE_DELETE {} \; 2>/dev/null || true

        # Remove empty subdirectories
        find "$SESSION_DIR" -type d -empty -delete 2>/dev/null || true
    fi

    # Clean temporary Python files
    find /tmp -maxdepth 2 -type f -name "sandbox_*.py" -exec $SECURE_DELETE {} \; 2>/dev/null || true

    # Clear Python bytecode cache
    find "$REPORTALIN_HOME" -type d -name "__pycache__" -exec rm -rf {} \; 2>/dev/null || true

    log_info "Nuclear clean complete"
}

# ============================================================
# Signal Handlers
# ============================================================

# SIGTERM trap for SLURM timeout failsafe
trap cleanup SIGTERM SIGINT SIGHUP EXIT

# ============================================================
# Initialization
# ============================================================

init_environment() {
    log_info "Initializing RePORTaLiN v2.0..."
    log_info "Mode: $REPORTALIN_MODE"
    log_info "Port: $REPORTALIN_PORT"
    log_info "Data directory: $REPORTALIN_DATA_DIR"

    # Create required directories
    mkdir -p "$SESSION_DIR"
    mkdir -p "$LOG_DIR"

    # Set restrictive permissions on session directory
    chmod 700 "$SESSION_DIR"

    # Verify data directory
    if [ ! -d "$REPORTALIN_DATA_DIR" ]; then
        log_warn "Data directory not found: $REPORTALIN_DATA_DIR"
    fi

    # Verify config file
    if [ -f "$REPORTALIN_CONFIG" ]; then
        log_info "Using config: $REPORTALIN_CONFIG"
    else
        log_warn "Config file not found: $REPORTALIN_CONFIG"
    fi

    # Export environment
    export REPORTALIN_SESSION_DIR="$SESSION_DIR"
    export REPORTALIN_LOG_DIR="$LOG_DIR"
}

# ============================================================
# SSH Tunnel Instructions (for SLURM)
# ============================================================

print_ssh_tunnel_instructions() {
    local hostname=$(hostname -f 2>/dev/null || hostname)
    local port="$REPORTALIN_PORT"

    echo ""
    echo "============================================================"
    echo "  RePORTaLiN v2.0 - Web Interface Running"
    echo "============================================================"
    echo ""
    echo "  To access the web interface, set up an SSH tunnel:"
    echo ""
    echo "  From your local machine, run:"
    echo ""
    echo "    ssh -L ${port}:${hostname}:${port} <your_username>@<login_node>"
    echo ""
    echo "  Then open in your browser:"
    echo ""
    echo "    http://localhost:${port}"
    echo ""
    echo "============================================================"
    echo ""
}

# ============================================================
# Mode-Specific Startup
# ============================================================

start_user_mode() {
    log_info "Starting in User Mode..."

    # Streamlit configuration for production
    export STREAMLIT_SERVER_PORT="$REPORTALIN_PORT"
    export STREAMLIT_SERVER_ADDRESS="0.0.0.0"
    export STREAMLIT_SERVER_HEADLESS="true"
    export STREAMLIT_BROWSER_GATHER_USAGE_STATS="false"
    export STREAMLIT_SERVER_FILE_WATCHER_TYPE="none"
    export STREAMLIT_LOGGER_LEVEL="warning"

    print_ssh_tunnel_instructions

    # Start Streamlit with uv
    cd "$REPORTALIN_HOME"
    uv run streamlit run app/main.py &
    echo $! > "$PID_FILE"

    log_info "Streamlit started with PID $(cat $PID_FILE)"

    # Wait for the process
    wait
}

start_debug_mode() {
    log_info "Starting in Debug Mode..."

    # Enable verbose logging
    export STREAMLIT_LOGGER_LEVEL="debug"
    export PYTHONVERBOSE="1"
    export REPORTALIN_DEBUG="1"

    # Streamlit configuration for debugging
    export STREAMLIT_SERVER_PORT="$REPORTALIN_PORT"
    export STREAMLIT_SERVER_ADDRESS="0.0.0.0"
    export STREAMLIT_SERVER_HEADLESS="true"
    export STREAMLIT_BROWSER_GATHER_USAGE_STATS="false"
    export STREAMLIT_SERVER_RUN_ON_SAVE="true"

    print_ssh_tunnel_instructions

    echo ""
    log_info "Debug mode enabled - extended logging active"
    log_info "Session directory: $SESSION_DIR"
    log_info "Log directory: $LOG_DIR"
    echo ""

    # Start Streamlit with uv and debug output
    cd "$REPORTALIN_HOME"
    uv run streamlit run app/main.py --logger.level=debug 2>&1 | tee "$LOG_DIR/debug_$(date +%Y%m%d_%H%M%S).log" &
    echo $! > "$PID_FILE"

    log_info "Streamlit started with PID $(cat $PID_FILE)"

    # Wait for the process
    wait
}

# ============================================================
# Main
# ============================================================

main() {
    # Initialize environment
    init_environment

    # Start based on mode
    case "$REPORTALIN_MODE" in
        user)
            start_user_mode
            ;;
        debug)
            start_debug_mode
            ;;
        *)
            log_error "Unknown mode: $REPORTALIN_MODE"
            log_error "Valid modes: user, debug"
            exit 1
            ;;
    esac
}

# Run main
main "$@"
