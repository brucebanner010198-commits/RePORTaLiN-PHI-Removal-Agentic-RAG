"""AES-GCM keyvault for PHI mapping artifacts.

Stores PHI→pseudonym mappings encrypted at rest with AES-256-GCM.
This module is NEVER imported during query/LLM operations.

Phase 3.2 (main.instructions.md §3.2):
  * Store mapping artifacts encrypted (AES-GCM) in output/{study}/keyvault/.
  * Never use mapping artifacts during Q&A.
  * Never mount keyvault into any LLM runtime.
"""

from __future__ import annotations

import json
import os
import secrets
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

__all__ = ["Keyvault"]

_NONCE_BYTES = 12  # AES-GCM standard
_KEY_BYTES = 32  # AES-256


class Keyvault:
    """AES-256-GCM encrypted storage for PHI mapping artifacts.

    Args:
        vault_dir: Directory under output/{study}/keyvault/.
        key: 32-byte AES key. Auto-generated and persisted if None.
    """

    def __init__(self, vault_dir: str | Path, *, key: bytes | None = None) -> None:
        self.vault_dir = Path(vault_dir)
        self.vault_dir.mkdir(parents=True, exist_ok=True)
        self._key_path = self.vault_dir / ".vault_key"

        if key:
            self._key = key
        elif self._key_path.exists():
            self._key = self._key_path.read_bytes()
        else:
            self._key = secrets.token_bytes(_KEY_BYTES)
            # Restrict permissions: owner-only read/write
            self._key_path.write_bytes(self._key)
            os.chmod(self._key_path, 0o600)

        self._gcm = AESGCM(self._key)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def save(self, name: str, data: dict[str, Any]) -> Path:
        """Encrypt and persist a mapping artifact as *name*.enc."""
        plaintext = json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
        nonce = secrets.token_bytes(_NONCE_BYTES)
        ciphertext = self._gcm.encrypt(nonce, plaintext, None)
        out = self.vault_dir / f"{name}.enc"
        out.write_bytes(nonce + ciphertext)
        os.chmod(out, 0o600)
        return out

    def load(self, name: str) -> dict[str, Any]:
        """Decrypt and return a mapping artifact."""
        raw = (self.vault_dir / f"{name}.enc").read_bytes()
        nonce, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:]
        plaintext = self._gcm.decrypt(nonce, ciphertext, None)
        return json.loads(plaintext)

    @property
    def key(self) -> bytes:
        """Return the raw AES key (for external secure storage)."""
        return self._key
