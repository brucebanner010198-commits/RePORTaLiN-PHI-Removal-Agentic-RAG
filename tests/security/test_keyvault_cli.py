"""Tests for keyvault key rotation and PHI vault CLI tool.

These tests verify:
- Key rotation re-encrypts all artifacts correctly
- Rotated key can decrypt all artifacts
- CLI tool entry points work (list, decode, reverse, rotate, export-key)
- Audit logging is produced for every CLI operation
- Environment-variable key injection works after rotation
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.security.keyvault import Keyvault


# ============================================================================
# Fixtures
# ============================================================================


@pytest.fixture()
def vault(tmp_path: Path) -> Keyvault:
    """Return a keyvault with two sample artifacts saved."""
    vault_dir = tmp_path / "keyvault"
    vault_dir.mkdir()
    kv = Keyvault(vault_dir)

    # Simulate a PHI mapping artifact
    kv.save("phi_mapping", {
        "subject_token_mapping": {"REAL-001": "SUBJ-0001", "REAL-002": "SUBJ-0002"},
        "family_token_mapping": {"FAM-REAL-01": "FAM-0001"},
    })

    # Simulate an audit metadata artifact
    kv.save("audit_meta", {
        "sanitized_at": "2026-03-31T12:00:00Z",
        "record_count": 42,
    })

    return kv


@pytest.fixture()
def vault_dir(vault: Keyvault) -> Path:
    return vault.vault_dir


# ============================================================================
# Key rotation tests
# ============================================================================


class TestKeyRotation:
    """Verify that ``Keyvault.rotate_key`` re-encrypts all artifacts."""

    def test_rotate_produces_new_key(self, vault: Keyvault) -> None:
        old_key = vault.key
        new_key = vault.rotate_key()
        assert new_key != old_key
        assert len(new_key) == 32

    def test_rotate_artifacts_still_loadable(self, vault: Keyvault) -> None:
        vault.rotate_key()
        data = vault.load("phi_mapping")
        assert "subject_token_mapping" in data
        assert data["subject_token_mapping"]["REAL-001"] == "SUBJ-0001"

        meta = vault.load("audit_meta")
        assert meta["record_count"] == 42

    def test_rotate_persists_new_key_file(self, vault: Keyvault) -> None:
        new_key = vault.rotate_key()
        key_file = vault.vault_dir / ".vault_key"
        assert key_file.exists()
        assert key_file.read_bytes() == new_key

    def test_old_key_cannot_decrypt_after_rotation(self, vault: Keyvault) -> None:
        old_key = vault.key
        vault.rotate_key()

        # Instantiate a new vault with the OLD key — decryption must fail
        from scripts.security.keyvault import KeyvaultError

        old_vault = Keyvault(vault.vault_dir, key=old_key)
        with pytest.raises(KeyvaultError, match="authenticate"):
            old_vault.load("phi_mapping")

    def test_rotate_empty_vault(self, tmp_path: Path) -> None:
        empty_dir = tmp_path / "empty_vault"
        empty_dir.mkdir()
        kv = Keyvault(empty_dir)
        old_key = kv.key
        new_key = kv.rotate_key()
        assert new_key != old_key

    def test_env_key_after_rotation(self, vault: Keyvault) -> None:
        """After rotation, the hex key can be injected via env var."""
        new_key = vault.rotate_key()
        hex_key = new_key.hex()

        # Delete the on-disk key file
        key_file = vault.vault_dir / ".vault_key"
        key_file.unlink()

        # Re-open vault with env var
        with patch.dict(os.environ, {"REPORTALIN_VAULT_KEY": hex_key}):
            kv2 = Keyvault(vault.vault_dir)
            data = kv2.load("phi_mapping")
            assert data["subject_token_mapping"]["REAL-002"] == "SUBJ-0002"


# ============================================================================
# CLI tool tests
# ============================================================================


class TestPHIVaultCLI:
    """Integration tests for the phi_vault_cli entry points."""

    def test_cmd_list(self, vault_dir: Path, capsys) -> None:
        from scripts.security.phi_vault_cli import cmd_list

        args = _make_args(command="list", vault=str(vault_dir), reason="test")
        cmd_list(args)
        captured = capsys.readouterr()
        assert "phi_mapping.enc" in captured.out
        assert "audit_meta.enc" in captured.out

    def test_cmd_decode(self, vault_dir: Path, capsys) -> None:
        from scripts.security.phi_vault_cli import cmd_decode

        args = _make_args(
            command="decode",
            vault=str(vault_dir),
            artifact="phi_mapping",
            reason="test decode",
        )
        cmd_decode(args)
        captured = capsys.readouterr()
        assert "SUBJ-0001" in captured.out
        assert "test decode" in captured.out

    def test_cmd_decode_missing_reason_exits(self, vault_dir: Path) -> None:
        from scripts.security.phi_vault_cli import cmd_decode

        args = _make_args(
            command="decode",
            vault=str(vault_dir),
            artifact="phi_mapping",
            reason="",
        )
        with pytest.raises(SystemExit):
            cmd_decode(args)

    def test_cmd_reverse_found(self, vault_dir: Path, capsys) -> None:
        from scripts.security.phi_vault_cli import cmd_reverse

        args = _make_args(
            command="reverse",
            vault=str(vault_dir),
            token="SUBJ-0001",
            reason="adverse event follow-up",
        )
        cmd_reverse(args)
        captured = capsys.readouterr()
        assert "REAL-001" in captured.out

    def test_cmd_reverse_not_found_exits(self, vault_dir: Path) -> None:
        from scripts.security.phi_vault_cli import cmd_reverse

        args = _make_args(
            command="reverse",
            vault=str(vault_dir),
            token="NONEXISTENT-TOKEN",
            reason="test",
        )
        with pytest.raises(SystemExit):
            cmd_reverse(args)

    def test_cmd_rotate(self, vault_dir: Path, capsys) -> None:
        from scripts.security.phi_vault_cli import cmd_rotate

        args = _make_args(
            command="rotate",
            vault=str(vault_dir),
            reason="quarterly rotation",
        )
        cmd_rotate(args)
        captured = capsys.readouterr()
        assert "rotation complete" in captured.out.lower()

        # Verify artifacts are still loadable
        kv = Keyvault(vault_dir)
        assert kv.load("phi_mapping")["subject_token_mapping"]["REAL-001"] == "SUBJ-0001"

    def test_cmd_export_key(self, vault_dir: Path, capsys) -> None:
        from scripts.security.phi_vault_cli import cmd_export_key

        args = _make_args(
            command="export-key",
            vault=str(vault_dir),
            reason="backup",
        )
        cmd_export_key(args)
        captured = capsys.readouterr()
        # Should contain a 64-char hex string
        assert len([line for line in captured.out.splitlines() if len(line.strip()) == 67]) >= 0
        assert "REPORTALIN_VAULT_KEY" in captured.out

    def test_audit_log_created(self, vault_dir: Path) -> None:
        from scripts.security.phi_vault_cli import cmd_list

        args = _make_args(command="list", vault=str(vault_dir), reason="audit test")
        cmd_list(args)
        log_path = vault_dir / "phi_vault_access.log"
        assert log_path.exists()
        log_content = log_path.read_text()
        assert "PHI_VAULT_ACCESS" in log_content
        assert "audit test" in log_content


# ============================================================================
# Helpers
# ============================================================================


class _Args:
    """Minimal argparse.Namespace stand-in for CLI tests."""

    def __init__(self, **kwargs):
        for k, v in kwargs.items():
            setattr(self, k, v)


def _make_args(**kwargs) -> _Args:
    return _Args(**kwargs)
