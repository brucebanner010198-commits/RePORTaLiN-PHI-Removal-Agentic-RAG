"""Tests for scripts/security/vault.py — AES-256-GCM keyvault."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from scripts.security.vault import Keyvault, KeyvaultError


class TestKeyvaultInit:
    def test_init_creates_directory(self, tmp_path: Path) -> None:
        vault_dir = tmp_path / "vault"
        kv = Keyvault(vault_dir, key=os.urandom(32))
        assert vault_dir.is_dir()
        assert len(kv.key) == 32

    def test_init_auto_generates_key(self, tmp_path: Path) -> None:
        kv = Keyvault(tmp_path / "vault")
        assert len(kv.key) == 32

    def test_init_rejects_short_key(self, tmp_path: Path) -> None:
        with pytest.raises(KeyvaultError):
            Keyvault(tmp_path / "vault", key=os.urandom(16))

    def test_key_hex_is_hex_string(self, keyvault_fixture: Keyvault) -> None:
        hex_str = keyvault_fixture.key_hex
        assert isinstance(hex_str, str)
        assert len(hex_str) == 64
        int(hex_str, 16)  # validates hex


class TestKeyvaultSaveLoad:
    def test_save_and_load_roundtrip(self, keyvault_fixture: Keyvault) -> None:
        data: dict[str, Any] = {"mappings": {"SUBJ001": "TOK001"}, "count": 42}
        keyvault_fixture.save("test_mapping", data)
        loaded = keyvault_fixture.load("test_mapping")
        assert loaded == data

    def test_save_returns_path(self, keyvault_fixture: Keyvault) -> None:
        path = keyvault_fixture.save("my_data", {"a": 1})
        assert isinstance(path, Path)
        assert path.exists()

    def test_load_missing_raises(self, keyvault_fixture: Keyvault) -> None:
        with pytest.raises(FileNotFoundError):
            keyvault_fixture.load("nonexistent")

    def test_wrong_key_fails(self, tmp_path: Path) -> None:
        key1 = os.urandom(32)
        key2 = os.urandom(32)
        kv1 = Keyvault(tmp_path / "vault", key=key1)
        kv1.save("secret", {"x": 1})

        kv2 = Keyvault(tmp_path / "vault", key=key2)
        with pytest.raises(Exception):  # noqa: B017
            kv2.load("secret")

    def test_overwrite_preserves_latest(self, keyvault_fixture: Keyvault) -> None:
        keyvault_fixture.save("item", {"v": 1})
        keyvault_fixture.save("item", {"v": 2})
        assert keyvault_fixture.load("item") == {"v": 2}


class TestKeyvaultRotateKey:
    def test_rotate_key_returns_new_key(self, keyvault_fixture: Keyvault) -> None:
        old_key = keyvault_fixture.key
        new_key = keyvault_fixture.rotate_key()
        assert new_key != old_key
        assert len(new_key) == 32

    def test_rotate_key_updates_property(self, keyvault_fixture: Keyvault) -> None:
        old_hex = keyvault_fixture.key_hex
        keyvault_fixture.rotate_key()
        assert keyvault_fixture.key_hex != old_hex
