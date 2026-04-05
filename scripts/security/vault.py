"""Canonical AES-GCM keyvault for PHI mapping artifacts.

This module provides encrypted-at-rest storage for PHI-to-pseudonym mapping
artifacts under the study-scoped keyvault directory:

    output/{STUDY_NAME}/keyvault/

It is intentionally outside the retrieval and LLM runtime path. Query-time code
must never read from this module's artifacts.

Design rules (Rectifier Vault Model):
- Mapping artifacts are encrypted with AES-256-GCM.
- A fresh 12-byte nonce is generated for every save operation.
- Key files and ciphertext artifacts are written owner-only where the platform supports it.
- Artifact writes are atomic.
- Artifact names are validated and cannot traverse directories.
- The vault key can be injected via the ``REPORTALIN_VAULT_KEY`` env var
  (hex-encoded 32 bytes) so the on-disk ``.vault_key`` file can be deleted
  after extraction for maximum security ("lost key = lost data").
- Every ``load()`` and ``save()`` call emits a structured PHI audit event.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import tempfile
from pathlib import Path
from typing import Any, cast

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

import config
from scripts.security.secure_env import assert_not_raw, assert_output_not_in_data

__all__ = ["Keyvault", "KeyvaultError"]

_NONCE_BYTES = 12
_KEY_BYTES = 32
_ATOMIC_WRITE_SUFFIX = ".tmp"
_TEMP_PREFIX = config.TEMP_PREFIX_KEYVAULT

# Environment variable for external key injection (hex-encoded 32 bytes = 64 hex chars).
# When set, the on-disk .vault_key file is not required and can be safely deleted
# after extraction — achieving the "lost key = lost data" guarantee.
_VAULT_KEY_ENV_VAR = "REPORTALIN_VAULT_KEY"

_audit_log = logging.getLogger("reportalin.phi_audit")
_log = logging.getLogger(__name__)


class KeyvaultError(ValueError):
    """Raised when keyvault configuration or encrypted artifact handling is invalid."""


class Keyvault:
    """AES-256-GCM encrypted storage for PHI mapping artifacts.

    Args:
        vault_dir: Directory under ``output/{study}/keyvault/``.
        key: Optional explicit 32-byte AES key.
    """

    def __init__(self, vault_dir: str | Path, *, key: bytes | None = None) -> None:
        self.vault_dir = Path(vault_dir).resolve()
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        # Keyvault is the *authorized writer* of the keyvault zone.
        # We only guard against writing into raw data or the data/ tree.
        assert_not_raw(self.vault_dir)
        assert_output_not_in_data(self.vault_dir)
        self._key_path = self.vault_dir / ".vault_key"

        if key is not None:
            # Explicit key provided by caller (e.g. test fixture or CLI tool).
            if not isinstance(key, bytes) or len(key) != _KEY_BYTES:
                raise KeyvaultError("Explicit key must be exactly 32 bytes for AES-256-GCM")
            self._key = key
        elif os.environ.get(_VAULT_KEY_ENV_VAR):
            # Key injected via environment variable (hex-encoded).
            # This supports the "Rectifier Vault" model where the on-disk
            # .vault_key can be deleted after extraction, and the Rectifier
            # provides the key externally (HSM, encrypted USB, etc.).
            try:
                env_key = bytes.fromhex(os.environ[_VAULT_KEY_ENV_VAR])
            except ValueError as exc:
                raise KeyvaultError(
                    f"{_VAULT_KEY_ENV_VAR} must be a hex-encoded 32-byte key (64 hex chars)"
                ) from exc
            if len(env_key) != _KEY_BYTES:
                raise KeyvaultError(
                    f"{_VAULT_KEY_ENV_VAR} must be exactly 32 bytes (64 hex chars), "
                    f"got {len(env_key)} bytes"
                )
            self._key = env_key
        elif self._key_path.exists():
            self._key = self._key_path.read_bytes()
            if len(self._key) != _KEY_BYTES:
                raise KeyvaultError("Persisted keyvault key must be exactly 32 bytes")
        else:
            self._key = AESGCM.generate_key(bit_length=256)
            self._atomic_write_bytes(self._key_path, self._key)
            self._chmod_owner_only(self._key_path)

        self._gcm = AESGCM(self._key)

    def _artifact_path(self, name: str) -> Path:
        """Return the validated artifact path for *name*."""
        if not isinstance(name, str) or not name.strip():  # type: ignore[reportUnnecessaryIsinstance]  # runtime guard
            raise KeyvaultError("Artifact name must be a non-empty string")
        normalized = name.strip()
        if normalized in {".", ".."}:
            raise KeyvaultError("Artifact name is invalid")
        if any(sep in normalized for sep in ("/", "\\")):
            raise KeyvaultError("Artifact name must not contain path separators")
        if normalized.endswith(".enc"):
            normalized = normalized[:-4]
        if not normalized:
            raise KeyvaultError("Artifact name is invalid")

        out = (self.vault_dir / f"{normalized}.enc").resolve()
        try:
            out.relative_to(self.vault_dir)
        except ValueError as exc:
            raise KeyvaultError("Artifact path escapes keyvault directory") from exc
        return out

    @staticmethod
    def _chmod_owner_only(path: Path) -> None:
        """Restrict file permissions to owner read/write where supported."""
        try:
            os.chmod(path, 0o600)
        except OSError as exc:
            _log.warning("Failed to set owner-only permissions on %s: %s", path, exc)

    def _atomic_write_bytes(self, output_path: Path, payload: bytes) -> None:
        """Write bytes atomically using a sibling temporary file."""
        output_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=output_path.parent,
                prefix=_TEMP_PREFIX,
                suffix=_ATOMIC_WRITE_SUFFIX,
                delete=False,
            ) as fh:
                tmp_path = Path(fh.name)
                fh.write(payload)
            self._chmod_owner_only(tmp_path)
            tmp_path.replace(output_path)
            self._chmod_owner_only(output_path)
        finally:
            if tmp_path is not None and tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    def save(self, name: str, data: dict[str, Any]) -> Path:
        """Encrypt and persist a mapping artifact as ``{name}.enc``."""
        if not isinstance(data, dict):  # type: ignore[reportUnnecessaryIsinstance]  # runtime guard
            raise KeyvaultError("Keyvault artifacts must be JSON objects")

        out = self._artifact_path(name)
        plaintext = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
        nonce = secrets.token_bytes(_NONCE_BYTES)
        aad = out.name.encode("utf-8")
        ciphertext = self._gcm.encrypt(nonce, plaintext, aad)
        self._atomic_write_bytes(out, nonce + ciphertext)

        _audit_log.info(
            "keyvault SAVE: artifact=%s vault=%s size=%d",
            name,
            self.vault_dir,
            len(ciphertext),
            extra={
                "extra": {
                    "event": "keyvault_save",
                    "artifact": name,
                    "vault_dir": str(self.vault_dir),
                    "ciphertext_bytes": len(ciphertext),
                }
            },
        )
        return out

    def load(self, name: str) -> dict[str, Any]:
        """Decrypt and return a mapping artifact.

        Every load operation is audit-logged with the artifact name and vault
        directory.  This supports the Rectifier Vault model where every access
        to PHI mappings must be traceable.
        """
        path = self._artifact_path(name)
        if not path.is_file():
            _audit_log.warning(
                "keyvault LOAD FAILED (not found): artifact=%s vault=%s",
                name,
                self.vault_dir,
                extra={
                    "extra": {
                        "event": "keyvault_load_failed",
                        "artifact": name,
                        "vault_dir": str(self.vault_dir),
                        "reason": "not_found",
                    }
                },
            )
            raise FileNotFoundError(f"Keyvault artifact not found: {path}")

        raw = path.read_bytes()
        if len(raw) <= _NONCE_BYTES:
            raise KeyvaultError(f"Encrypted artifact is truncated or invalid: {path}")

        nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
        try:
            plaintext = self._gcm.decrypt(nonce, ciphertext, path.name.encode("utf-8"))
        except InvalidTag as exc:
            _audit_log.warning(
                "keyvault LOAD FAILED (auth): artifact=%s vault=%s",
                name,
                self.vault_dir,
                extra={
                    "extra": {
                        "event": "keyvault_load_failed",
                        "artifact": name,
                        "vault_dir": str(self.vault_dir),
                        "reason": "authentication_failed",
                    }
                },
            )
            raise KeyvaultError(f"Failed to authenticate encrypted artifact: {path}") from exc

        try:
            payload = json.loads(plaintext)
        except json.JSONDecodeError as exc:
            raise KeyvaultError(f"Decrypted artifact is not valid JSON: {path}") from exc
        if not isinstance(payload, dict):
            raise KeyvaultError(f"Decrypted artifact must be a JSON object: {path}")

        _audit_log.info(
            "keyvault LOAD: artifact=%s vault=%s",
            name,
            self.vault_dir,
            extra={
                "extra": {
                    "event": "keyvault_load",
                    "artifact": name,
                    "vault_dir": str(self.vault_dir),
                }
            },
        )
        return cast(dict[str, Any], payload)

    @property
    def key(self) -> bytes:
        """Return the raw AES key for external secure storage integration."""
        return self._key

    @property
    def key_hex(self) -> str:
        """Return the AES key as a hex string for env-var export.

        The Rectifier should extract this value once, store it in a secure
        external location (HSM, encrypted USB, password manager), and then
        optionally delete the on-disk ``.vault_key`` file for maximum security.

        Usage::

            export REPORTALIN_VAULT_KEY=$(python -c "
                from scripts.security.vault import Keyvault
                v = Keyvault('output/Indo-VAP/keyvault/')
                print(v.key_hex)
            ")
        """
        return self._key.hex()

    def rotate_key(self) -> bytes:
        """Re-encrypt all artifacts with a fresh AES-256-GCM key.

        This method:
        1. Generates a new 32-byte AES key.
        2. Decrypts every ``.enc`` artifact with the current key.
        3. Re-encrypts each artifact with the new key.
        4. Persists the new key to ``.vault_key``.

        Returns the new key bytes.  The caller (Rectifier) must securely store
        the new key and discard the old one.

        Raises:
            KeyvaultError: if any artifact fails decryption or re-encryption.
        """
        # Discover all encrypted artifacts
        artifacts: list[str] = []
        for enc_file in sorted(self.vault_dir.glob("*.enc")):
            name = enc_file.stem  # strip .enc
            artifacts.append(name)

        if not artifacts:
            _audit_log.info(
                "keyvault ROTATE: no artifacts to rotate in %s",
                self.vault_dir,
            )
            new_key = AESGCM.generate_key(bit_length=256)
            self._key = new_key
            self._gcm = AESGCM(self._key)
            self._atomic_write_bytes(self._key_path, self._key)
            self._chmod_owner_only(self._key_path)
            return new_key

        # Decrypt all artifacts with current key
        decrypted: dict[str, dict[str, Any]] = {}
        for name in artifacts:
            decrypted[name] = self.load(name)

        # Generate new key and re-initialize cipher
        new_key = AESGCM.generate_key(bit_length=256)
        self._key = new_key
        self._gcm = AESGCM(self._key)

        # Re-encrypt all artifacts with new key
        for name, data in decrypted.items():
            self.save(name, data)

        # Persist new key
        self._atomic_write_bytes(self._key_path, self._key)
        self._chmod_owner_only(self._key_path)

        _audit_log.info(
            "keyvault ROTATE: %d artifacts re-encrypted in %s",
            len(artifacts),
            self.vault_dir,
            extra={
                "extra": {
                    "event": "keyvault_rotate",
                    "vault_dir": str(self.vault_dir),
                    "artifacts_rotated": len(artifacts),
                }
            },
        )
        return new_key
