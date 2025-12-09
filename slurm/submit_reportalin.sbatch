#!/bin/bash
#SBATCH --job-name=reportalin_v2
#SBATCH --output=reportalin_%j.out
#SBATCH --error=reportalin_%j.err
#SBATCH --time=08:00:00
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --partition=interactive

# ============================================================
# RePORTaLiN v2.0 SLURM Submission Script
# ============================================================
#
# Usage:
#   sbatch slurm/submit_reportalin.sbatch [options]
#
# Optional environment variables:
#   REPORTALIN_MODE: "user" (default) or "debug"
#   REPORTALIN_PORT: Web interface port (default: auto-assigned)
#   REPORTALIN_DATA_DIR: Path to data directory
#   REPORTALIN_CONFIG: Path to config.yaml
#
# Example:
#   REPORTALIN_MODE=debug sbatch slurm/submit_reportalin.sbatch
#
# ============================================================

# Load required modules (adjust for your HPC environment)
# module load singularity/3.8
# module load python/3.11

# ============================================================
# Configuration
# ============================================================

# Container image location
CONTAINER="${REPORTALIN_CONTAINER:-$HOME/containers/reportalin_v2.sif}"

# Fallback: use definition file to build if container doesn't exist
CONTAINER_DEF="${SLURM_SUBMIT_DIR}/singularity/reportalin_v2.def"

# Application settings
export REPORTALIN_MODE="${REPORTALIN_MODE:-user}"
export REPORTALIN_DATA_DIR="${REPORTALIN_DATA_DIR:-$SLURM_SUBMIT_DIR/data}"
export REPORTALIN_CONFIG="${REPORTALIN_CONFIG:-$SLURM_SUBMIT_DIR/config/config.yaml}"

# Auto-assign port based on job ID to avoid conflicts
BASE_PORT=8500
export REPORTALIN_PORT="${REPORTALIN_PORT:-$((BASE_PORT + (SLURM_JOB_ID % 1000)))}"

# Bind mounts for data access
BIND_PATHS="$SLURM_SUBMIT_DIR:/app,$REPORTALIN_DATA_DIR:/app/data:ro"

# Session directory (uses local scratch if available)
if [ -n "$SLURM_TMPDIR" ]; then
    SESSION_DIR="$SLURM_TMPDIR/reportalin_sessions"
else
    SESSION_DIR="/tmp/reportalin_sessions_${SLURM_JOB_ID}"
fi
export REPORTALIN_SESSION_DIR="$SESSION_DIR"

# ============================================================
# Logging
# ============================================================

log_info() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [INFO] $1"
}

log_error() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] [ERROR] $1" >&2
}

# ============================================================
# Pre-flight Checks
# ============================================================

log_info "============================================================"
log_info "RePORTaLiN v2.0 - SLURM Job Starting"
log_info "============================================================"
log_info "Job ID: $SLURM_JOB_ID"
log_info "Node: $SLURMD_NODENAME"
log_info "CPUs: $SLURM_CPUS_ON_NODE"
log_info "Memory: $SLURM_MEM_PER_NODE MB"
log_info "Mode: $REPORTALIN_MODE"
log_info "Port: $REPORTALIN_PORT"
log_info "============================================================"

# Check for container image
if [ ! -f "$CONTAINER" ]; then
    log_error "Container image not found: $CONTAINER"
    log_info "Attempting to build from definition file..."

    if [ -f "$CONTAINER_DEF" ]; then
        singularity build --fakeroot "$CONTAINER" "$CONTAINER_DEF"
    else
        log_error "Definition file not found: $CONTAINER_DEF"
        log_error "Please build the container first:"
        log_error "  singularity build reportalin_v2.sif singularity/reportalin_v2.def"
        exit 1
    fi
fi

# Verify data directory
if [ ! -d "$REPORTALIN_DATA_DIR" ]; then
    log_error "Data directory not found: $REPORTALIN_DATA_DIR"
    exit 1
fi

# Create session directory
mkdir -p "$SESSION_DIR"
chmod 700 "$SESSION_DIR"

# ============================================================
# SSH Tunnel Instructions
# ============================================================

HOSTNAME=$(hostname -f 2>/dev/null || hostname)
LOGIN_NODE="${SLURM_CLUSTER_NAME:-your-login-node}"

echo ""
echo "============================================================"
echo "  SSH TUNNEL SETUP INSTRUCTIONS"
echo "============================================================"
echo ""
echo "  To access the RePORTaLiN web interface, run this command"
echo "  on your LOCAL machine (laptop/desktop):"
echo ""
echo "    ssh -N -L ${REPORTALIN_PORT}:${HOSTNAME}:${REPORTALIN_PORT} ${USER}@${LOGIN_NODE}"
echo ""
echo "  Then open your browser to:"
echo ""
echo "    http://localhost:${REPORTALIN_PORT}"
echo ""
echo "  Alternative (two-hop tunnel):"
echo ""
echo "    ssh -J ${USER}@${LOGIN_NODE} -L ${REPORTALIN_PORT}:localhost:${REPORTALIN_PORT} ${USER}@${HOSTNAME}"
echo ""
echo "============================================================"
echo ""

# ============================================================
# Run Container
# ============================================================

log_info "Starting Singularity container..."

# Singularity options
SINGULARITY_OPTS=(
    --cleanenv                          # Clean environment
    --contain                           # Contain the container
    --writable-tmpfs                    # Writable /tmp
    --bind "$BIND_PATHS"                # Mount data directories
    --bind "$SESSION_DIR:/tmp/reportalin_sessions"
    --env "REPORTALIN_MODE=$REPORTALIN_MODE"
    --env "REPORTALIN_PORT=$REPORTALIN_PORT"
    --env "REPORTALIN_DATA_DIR=/app/data"
    --env "REPORTALIN_CONFIG=/app/config/config.yaml"
)

# Optional: Add GPU support if available
if [ -n "$CUDA_VISIBLE_DEVICES" ]; then
    SINGULARITY_OPTS+=(--nv)
    log_info "GPU support enabled"
fi

# Run the container
singularity run "${SINGULARITY_OPTS[@]}" "$CONTAINER"

# ============================================================
# Cleanup (runs on job completion or cancellation)
# ============================================================

log_info "Job completed, cleaning up..."

# Remove session directory
if [ -d "$SESSION_DIR" ]; then
    # Secure delete if available
    if command -v shred &> /dev/null; then
        find "$SESSION_DIR" -type f -exec shred -u -z -n 3 {} \; 2>/dev/null || true
    fi
    rm -rf "$SESSION_DIR"
fi

log_info "Cleanup complete"
log_info "============================================================"
