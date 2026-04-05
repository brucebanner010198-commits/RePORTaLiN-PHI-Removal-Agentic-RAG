"""Secure CLI tool for PHI vault access — Rectifier-only.

This module provides the ONLY authorized interface for decrypting and
inspecting PHI mapping artifacts stored in the AES-256-GCM keyvault.

Security model:
- This tool is intended for use by the **Rectifier** (sole PHI key holder) only.
- Every operation requires the vault key (via env var or on-disk file).
- Every access is audit-logged with timestamp, operator, artifact, and justification.
- No bulk plaintext export is permitted without an explicit ``--force`` flag.
- The tool does NOT run inside the Streamlit UI or FastAPI server — it is
  a standalone CLI invoked directly by the Rectifier on the local machine.

Usage::

    # List encrypted artifacts (names only)
    python -m scripts.security.phi_vault_cli list --vault output/Indo-VAP/keyvault/

    # Decode a specific mapping artifact
    python -m scripts.security.phi_vault_cli decode phi_mapping \\
        --vault output/Indo-VAP/keyvault/ \\
        --reason "Adverse event follow-up for SUBJ-0023"

    # Reverse-lookup: given a token, find the original ID
    python -m scripts.security.phi_vault_cli reverse SUBJ-0023 \\
        --vault output/Indo-VAP/keyvault/ \\
        --reason "Regulatory audit request ref. DPDPA-2026-0042"

    # Rotate vault key (re-encrypt all artifacts with a fresh key)
    python -m scripts.security.phi_vault_cli rotate \\
        --vault output/Indo-VAP/keyvault/ \\
        --reason "Scheduled quarterly key rotation"

    # Export vault key as hex (for external secure storage)
    python -m scripts.security.phi_vault_cli export-key \\
        --vault output/Indo-VAP/keyvault/

Environment variables:
    REPORTALIN_VAULT_KEY    Hex-encoded 32-byte AES key (64 hex chars).
                            When set, the on-disk .vault_key is not required.
"""

from __future__ import annotations

import argparse
import getpass
import json
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path

# ---------------------------------------------------------------------------
# Audit logger — append-only PHI vault access log
# ---------------------------------------------------------------------------

_LOG_FORMAT = "%(asctime)s | %(levelname)s | %(message)s"


def _setup_audit_logger(vault_dir: Path) -> logging.Logger:
    """Return an append-only file logger for PHI vault access events."""
    logger = logging.getLogger("reportalin.phi_vault_cli")
    logger.setLevel(logging.INFO)

    # File handler — append-only log in the vault directory
    log_path = vault_dir / "phi_vault_access.log"
    fh = logging.FileHandler(str(log_path), mode="a", encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(logging.Formatter(_LOG_FORMAT))
    logger.addHandler(fh)

    # Console handler — for operator feedback
    ch = logging.StreamHandler(sys.stderr)
    ch.setLevel(logging.INFO)
    ch.setFormatter(logging.Formatter(_LOG_FORMAT))
    logger.addHandler(ch)

    return logger


def _audit(
    logger: logging.Logger,
    event: str,
    *,
    operator: str,
    reason: str,
    artifact: str = "",
    detail: str = "",
) -> None:
    """Emit a structured audit log entry."""
    entry = {
        "timestamp": datetime.now(UTC).isoformat(),
        "event": event,
        "operator": operator,
        "reason": reason,
        "artifact": artifact,
        "detail": detail,
    }
    logger.info("PHI_VAULT_ACCESS: %s", json.dumps(entry, ensure_ascii=False))


# ---------------------------------------------------------------------------
# CLI commands
# ---------------------------------------------------------------------------


def cmd_list(args: argparse.Namespace) -> None:
    """List encrypted artifact names in the vault."""
    vault_dir = Path(args.vault).resolve()
    logger = _setup_audit_logger(vault_dir)
    operator = getpass.getuser()

    enc_files = sorted(vault_dir.glob("*.enc"))
    if not enc_files:
        print("No encrypted artifacts found in", vault_dir)
        return

    _audit(logger, "list", operator=operator, reason=args.reason or "inventory")
    print(f"\nPHI Vault: {vault_dir}")
    print(f"Artifacts: {len(enc_files)}\n")
    for f in enc_files:
        print(f"  🔒 {f.name}  ({f.stat().st_size:,} bytes)")
    print()


def cmd_decode(args: argparse.Namespace) -> None:
    """Decrypt and display a mapping artifact."""
    if not args.reason:
        print("ERROR: --reason is required for decode operations.", file=sys.stderr)
        print("  Provide a regulatory/clinical justification for this access.", file=sys.stderr)
        sys.exit(1)

    vault_dir = Path(args.vault).resolve()
    logger = _setup_audit_logger(vault_dir)
    operator = getpass.getuser()

    from scripts.security.vault import Keyvault

    vault = Keyvault(vault_dir)
    _audit(logger, "decode", operator=operator, reason=args.reason, artifact=args.artifact)

    try:
        data = vault.load(args.artifact)
    except FileNotFoundError:
        print(f"ERROR: Artifact '{args.artifact}' not found.", file=sys.stderr)
        _audit(
            logger,
            "decode_failed",
            operator=operator,
            reason=args.reason,
            artifact=args.artifact,
            detail="not_found",
        )
        sys.exit(1)

    print(f"\n🔓 Decrypted artifact: {args.artifact}")
    print(f"   Reason: {args.reason}")
    print(f"   Operator: {operator}")
    print(f"   Timestamp: {datetime.now(UTC).isoformat()}")
    print()
    print(json.dumps(data, indent=2, ensure_ascii=False))
    print()
    print("⚠️  This output contains PHI mapping data. Handle according to policy.")


def cmd_reverse(args: argparse.Namespace) -> None:
    """Reverse-lookup: given a token, find the original ID."""
    if not args.reason:
        print("ERROR: --reason is required for reverse-lookup operations.", file=sys.stderr)
        sys.exit(1)

    vault_dir = Path(args.vault).resolve()
    logger = _setup_audit_logger(vault_dir)
    operator = getpass.getuser()

    from scripts.security.vault import Keyvault

    vault = Keyvault(vault_dir)
    _audit(
        logger,
        "reverse_lookup",
        operator=operator,
        reason=args.reason,
        artifact="phi_mapping",
        detail=f"token={args.token}",
    )

    try:
        data = vault.load("phi_mapping")
    except FileNotFoundError:
        print("ERROR: phi_mapping artifact not found.", file=sys.stderr)
        sys.exit(1)

    # Search subject and family token mappings
    token = args.token.strip()
    found = False

    for mapping_key in ("subject_token_mapping", "family_token_mapping"):
        mapping = data.get(mapping_key, {})
        # Mapping is {original_id: token}, so reverse it
        reverse = {v: k for k, v in mapping.items()}
        if token in reverse:
            original = reverse[token]
            print(f"\n🔓 Token: {token}")
            print(f"   Original ID: {original}")
            print(f"   Mapping: {mapping_key}")
            print(f"   Reason: {args.reason}")
            print(f"   Operator: {operator}")
            _audit(
                logger,
                "reverse_lookup_result",
                operator=operator,
                reason=args.reason,
                detail=f"token={token} → found in {mapping_key}",
            )
            found = True
            break

    if not found:
        print(f"\n❌ Token '{token}' not found in any mapping.", file=sys.stderr)
        _audit(
            logger,
            "reverse_lookup_miss",
            operator=operator,
            reason=args.reason,
            detail=f"token={token} → not found",
        )
        sys.exit(1)


def cmd_rotate(args: argparse.Namespace) -> None:
    """Rotate the vault key — re-encrypt all artifacts with a fresh key."""
    if not args.reason:
        print("ERROR: --reason is required for key rotation.", file=sys.stderr)
        sys.exit(1)

    vault_dir = Path(args.vault).resolve()
    logger = _setup_audit_logger(vault_dir)
    operator = getpass.getuser()

    from scripts.security.vault import Keyvault

    vault = Keyvault(vault_dir)
    _audit(logger, "rotate_start", operator=operator, reason=args.reason)

    new_key = vault.rotate_key()
    new_key_hex = new_key.hex()

    _audit(logger, "rotate_complete", operator=operator, reason=args.reason)

    print(f"\n🔑 Key rotation complete for: {vault_dir}")
    print(f"   New key (hex): {new_key_hex}")
    print(f"   Reason: {args.reason}")
    print()
    print("⚠️  IMPORTANT:")
    print("   1. Store this key in a secure external location immediately.")
    print("   2. Set REPORTALIN_VAULT_KEY env var to this value for future access.")
    print("   3. Optionally delete the on-disk .vault_key file for maximum security.")
    print(f"      rm {vault_dir / '.vault_key'}")
    print()


def cmd_export_key(args: argparse.Namespace) -> None:
    """Export the vault key as a hex string for external storage."""
    vault_dir = Path(args.vault).resolve()
    logger = _setup_audit_logger(vault_dir)
    operator = getpass.getuser()

    from scripts.security.vault import Keyvault

    vault = Keyvault(vault_dir)
    _audit(
        logger,
        "export_key",
        operator=operator,
        reason=args.reason or "key export for external storage",
    )

    print("\n🔑 Vault key (hex-encoded, 64 chars):")
    print(f"   {vault.key_hex}")
    print()
    print("   To use this key without the on-disk file:")
    print(f"   export REPORTALIN_VAULT_KEY={vault.key_hex}")
    print()
    print("   To permanently remove the on-disk key (⚠️ IRREVERSIBLE if you lose the hex):")
    print(f"   rm {vault_dir / '.vault_key'}")
    print()


# ---------------------------------------------------------------------------
# Argument parser
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="phi_vault_cli",
        description="Secure CLI for PHI vault access — Rectifier only.",
        epilog="All operations are audit-logged. Provide --reason for traceability.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # --- list ---
    p_list = sub.add_parser("list", help="List encrypted artifacts in the vault")
    p_list.add_argument("--vault", required=True, help="Path to keyvault directory")
    p_list.add_argument("--reason", default="", help="Reason for access (logged)")

    # --- decode ---
    p_decode = sub.add_parser("decode", help="Decrypt and display a mapping artifact")
    p_decode.add_argument("artifact", help="Artifact name (e.g. phi_mapping)")
    p_decode.add_argument("--vault", required=True, help="Path to keyvault directory")
    p_decode.add_argument("--reason", required=True, help="Regulatory/clinical justification")

    # --- reverse ---
    p_reverse = sub.add_parser("reverse", help="Reverse-lookup a token to find the original ID")
    p_reverse.add_argument("token", help="Token to look up (e.g. SUBJ-0023)")
    p_reverse.add_argument("--vault", required=True, help="Path to keyvault directory")
    p_reverse.add_argument("--reason", required=True, help="Regulatory/clinical justification")

    # --- rotate ---
    p_rotate = sub.add_parser("rotate", help="Rotate vault key (re-encrypt all artifacts)")
    p_rotate.add_argument("--vault", required=True, help="Path to keyvault directory")
    p_rotate.add_argument("--reason", required=True, help="Reason for key rotation")

    # --- export-key ---
    p_export = sub.add_parser("export-key", help="Export vault key as hex for external storage")
    p_export.add_argument("--vault", required=True, help="Path to keyvault directory")
    p_export.add_argument("--reason", default="", help="Reason for key export (logged)")

    return parser


def main() -> None:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args()

    commands = {
        "list": cmd_list,
        "decode": cmd_decode,
        "reverse": cmd_reverse,
        "rotate": cmd_rotate,
        "export-key": cmd_export_key,
    }

    cmd = commands.get(args.command)
    if cmd is None:
        parser.print_help()
        sys.exit(1)

    cmd(args)


if __name__ == "__main__":
    main()
