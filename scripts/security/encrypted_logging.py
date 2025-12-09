"""
Encrypted Logging System

Provides asymmetric encryption for sensitive log data.
Only maintainers with the private key can decrypt logs.
"""

import sys
from pathlib import Path
from typing import Optional, Dict, Any, Union
from dataclasses import dataclass, field
from datetime import datetime
import json
import base64
import os
import hashlib
import logging
from logging.handlers import RotatingFileHandler
import gzip

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Cryptography imports (optional but recommended)
try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa, padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    from cryptography.hazmat.backends import default_backend
    CRYPTO_AVAILABLE = True
except ImportError:
    CRYPTO_AVAILABLE = False


@dataclass
class LogEncryptionConfig:
    """Configuration for encrypted logging."""

    # Key paths
    public_key_path: Optional[Path] = None
    private_key_path: Optional[Path] = None

    # Encryption settings
    enable_encryption: bool = True
    compress_logs: bool = True

    # Log settings
    log_dir: Path = field(default_factory=lambda: Path("logs"))
    max_log_size: int = 10 * 1024 * 1024  # 10MB
    backup_count: int = 5

    # Sensitive fields to always encrypt
    sensitive_fields: set = field(default_factory=lambda: {
        "patient_id", "subject_id", "ssn", "mrn", "dob",
        "name", "email", "phone", "address", "ip_address",
        "password", "token", "api_key", "secret"
    })


class LogEncryption:
    """
    Handles asymmetric encryption of log data.

    Uses RSA for key exchange and AES for data encryption.
    Only the maintainer's private key can decrypt logs.
    """

    def __init__(self, config: Optional[LogEncryptionConfig] = None):
        """Initialize log encryption."""
        self.config = config or LogEncryptionConfig()
        self._public_key = None
        self._private_key = None

        if not CRYPTO_AVAILABLE:
            self.config.enable_encryption = False

    def generate_keypair(self, key_size: int = 4096) -> tuple:
        """
        Generate a new RSA keypair for log encryption.

        Args:
            key_size: RSA key size in bits

        Returns:
            Tuple of (public_key_pem, private_key_pem)
        """
        if not CRYPTO_AVAILABLE:
            raise RuntimeError("cryptography library not available")

        # Generate private key
        private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=key_size,
            backend=default_backend()
        )

        # Get public key
        public_key = private_key.public_key()

        # Serialize keys
        private_pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        )

        public_pem = public_key.public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo
        )

        return public_pem, private_pem

    def save_keypair(
        self,
        public_key_path: Path,
        private_key_path: Path,
        key_size: int = 4096
    ):
        """Generate and save a new keypair to files."""
        public_pem, private_pem = self.generate_keypair(key_size)

        # Save public key (can be distributed)
        public_key_path.write_bytes(public_pem)
        os.chmod(public_key_path, 0o644)

        # Save private key (keep secure!)
        private_key_path.write_bytes(private_pem)
        os.chmod(private_key_path, 0o600)

        self.config.public_key_path = public_key_path
        self.config.private_key_path = private_key_path

    def load_public_key(self, key_path: Optional[Path] = None) -> bool:
        """Load public key for encryption."""
        if not CRYPTO_AVAILABLE:
            return False

        key_path = key_path or self.config.public_key_path
        if not key_path or not key_path.exists():
            return False

        try:
            key_data = key_path.read_bytes()
            self._public_key = serialization.load_pem_public_key(
                key_data,
                backend=default_backend()
            )
            return True
        except Exception:
            return False

    def load_private_key(self, key_path: Optional[Path] = None) -> bool:
        """Load private key for decryption."""
        if not CRYPTO_AVAILABLE:
            return False

        key_path = key_path or self.config.private_key_path
        if not key_path or not key_path.exists():
            return False

        try:
            key_data = key_path.read_bytes()
            self._private_key = serialization.load_pem_private_key(
                key_data,
                password=None,
                backend=default_backend()
            )
            return True
        except Exception:
            return False

    def encrypt(self, data: Union[str, bytes, dict]) -> str:
        """
        Encrypt data using hybrid RSA+AES encryption.

        Args:
            data: Data to encrypt (string, bytes, or dict)

        Returns:
            Base64-encoded encrypted data with embedded AES key
        """
        if not self.config.enable_encryption or not self._public_key:
            # Return data as-is if encryption disabled
            if isinstance(data, dict):
                return json.dumps(data)
            return str(data)

        # Convert to bytes
        if isinstance(data, dict):
            data = json.dumps(data).encode('utf-8')
        elif isinstance(data, str):
            data = data.encode('utf-8')

        # Compress if enabled
        if self.config.compress_logs:
            data = gzip.compress(data)

        # Generate random AES key
        aes_key = os.urandom(32)  # 256-bit
        iv = os.urandom(16)

        # Encrypt data with AES
        cipher = Cipher(
            algorithms.AES(aes_key),
            modes.GCM(iv),
            backend=default_backend()
        )
        encryptor = cipher.encryptor()
        ciphertext = encryptor.update(data) + encryptor.finalize()

        # Encrypt AES key with RSA public key
        encrypted_key = self._public_key.encrypt(
            aes_key,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None
            )
        )

        # Combine: encrypted_key + iv + tag + ciphertext
        envelope = {
            "v": 1,  # Version
            "k": base64.b64encode(encrypted_key).decode(),  # Encrypted AES key
            "i": base64.b64encode(iv).decode(),  # IV
            "t": base64.b64encode(encryptor.tag).decode(),  # GCM auth tag
            "c": base64.b64encode(ciphertext).decode(),  # Ciphertext
            "z": self.config.compress_logs  # Compressed flag
        }

        return f"ENC:{base64.b64encode(json.dumps(envelope).encode()).decode()}"

    def decrypt(self, encrypted_data: str) -> Union[str, dict]:
        """
        Decrypt data encrypted with encrypt().

        Args:
            encrypted_data: Base64-encoded encrypted data

        Returns:
            Decrypted data (string or dict if original was JSON)
        """
        if not encrypted_data.startswith("ENC:"):
            # Not encrypted
            try:
                return json.loads(encrypted_data)
            except json.JSONDecodeError:
                return encrypted_data

        if not self._private_key:
            raise RuntimeError("Private key required for decryption")

        # Parse envelope
        envelope_b64 = encrypted_data[4:]  # Remove "ENC:" prefix
        envelope = json.loads(base64.b64decode(envelope_b64))

        # Extract components
        encrypted_key = base64.b64decode(envelope["k"])
        iv = base64.b64decode(envelope["i"])
        tag = base64.b64decode(envelope["t"])
        ciphertext = base64.b64decode(envelope["c"])
        compressed = envelope.get("z", False)

        # Decrypt AES key with RSA private key
        aes_key = self._private_key.decrypt(
            encrypted_key,
            padding.OAEP(
                mgf=padding.MGF1(algorithm=hashes.SHA256()),
                algorithm=hashes.SHA256(),
                label=None
            )
        )

        # Decrypt data with AES
        cipher = Cipher(
            algorithms.AES(aes_key),
            modes.GCM(iv, tag),
            backend=default_backend()
        )
        decryptor = cipher.decryptor()
        plaintext = decryptor.update(ciphertext) + decryptor.finalize()

        # Decompress if needed
        if compressed:
            plaintext = gzip.decompress(plaintext)

        # Decode and return
        decoded = plaintext.decode('utf-8')
        try:
            return json.loads(decoded)
        except json.JSONDecodeError:
            return decoded

    def encrypt_field(self, field_name: str, value: Any) -> Any:
        """
        Encrypt a single field if it's sensitive.

        Args:
            field_name: Name of the field
            value: Field value

        Returns:
            Encrypted value if sensitive, original value otherwise
        """
        # Check if field is sensitive
        field_lower = field_name.lower()
        is_sensitive = any(
            sensitive in field_lower
            for sensitive in self.config.sensitive_fields
        )

        if is_sensitive and value is not None:
            return self.encrypt(str(value))
        return value


class EncryptedLogFormatter(logging.Formatter):
    """Log formatter that encrypts sensitive data."""

    def __init__(
        self,
        encryption: Optional[LogEncryption] = None,
        *args,
        **kwargs
    ):
        super().__init__(*args, **kwargs)
        self.encryption = encryption

    def format(self, record: logging.LogRecord) -> str:
        """Format log record, encrypting sensitive data."""
        # Get the formatted message
        message = super().format(record)

        # Encrypt if encryption is enabled
        if self.encryption and self.encryption.config.enable_encryption:
            # Create structured log entry
            log_entry = {
                "timestamp": datetime.utcnow().isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "message": message,
                "module": record.module,
                "function": record.funcName,
                "line": record.lineno
            }

            # Add extra fields
            if hasattr(record, "extra_data"):
                extra = record.extra_data
                for key, value in extra.items():
                    log_entry[key] = self.encryption.encrypt_field(key, value)

            return self.encryption.encrypt(log_entry)

        return message


class EncryptedLogger:
    """
    Secure logger with encrypted output.

    Features:
    - Asymmetric encryption of log data
    - Automatic sensitive field detection
    - Compressed and rotated log files
    - Decryption utility for maintainers
    """

    def __init__(
        self,
        name: str,
        config: Optional[LogEncryptionConfig] = None
    ):
        """
        Initialize encrypted logger.

        Args:
            name: Logger name
            config: Encryption configuration
        """
        self.name = name
        self.config = config or LogEncryptionConfig()
        self.encryption = LogEncryption(self.config)

        # Load public key if available
        if self.config.public_key_path:
            self.encryption.load_public_key()

        # Create logger
        self.logger = logging.getLogger(name)
        self.logger.setLevel(logging.DEBUG)

        # Setup handlers
        self._setup_handlers()

    def _setup_handlers(self):
        """Setup log handlers."""
        # Create log directory
        self.config.log_dir.mkdir(parents=True, exist_ok=True)

        # Encrypted file handler
        encrypted_log_path = self.config.log_dir / f"{self.name}_encrypted.log"
        file_handler = RotatingFileHandler(
            encrypted_log_path,
            maxBytes=self.config.max_log_size,
            backupCount=self.config.backup_count
        )
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(EncryptedLogFormatter(
            encryption=self.encryption,
            fmt="%(message)s"
        ))
        self.logger.addHandler(file_handler)

        # Console handler (no encryption, minimal info)
        console_handler = logging.StreamHandler()
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        ))
        self.logger.addHandler(console_handler)

    def _log(
        self,
        level: int,
        msg: str,
        extra_data: Optional[Dict[str, Any]] = None
    ):
        """Log a message with optional extra data."""
        record = self.logger.makeRecord(
            self.name, level, "", 0, msg, (), None
        )
        if extra_data:
            record.extra_data = extra_data
        self.logger.handle(record)

    def debug(self, msg: str, **kwargs):
        """Log debug message."""
        self._log(logging.DEBUG, msg, kwargs if kwargs else None)

    def info(self, msg: str, **kwargs):
        """Log info message."""
        self._log(logging.INFO, msg, kwargs if kwargs else None)

    def warning(self, msg: str, **kwargs):
        """Log warning message."""
        self._log(logging.WARNING, msg, kwargs if kwargs else None)

    def error(self, msg: str, **kwargs):
        """Log error message."""
        self._log(logging.ERROR, msg, kwargs if kwargs else None)

    def critical(self, msg: str, **kwargs):
        """Log critical message."""
        self._log(logging.CRITICAL, msg, kwargs if kwargs else None)

    def audit(self, action: str, user: str, resource: str, **kwargs):
        """
        Log an audit event.

        Args:
            action: Action performed (e.g., "access", "modify", "delete")
            user: User who performed the action
            resource: Resource affected
            **kwargs: Additional audit data
        """
        audit_data = {
            "audit_action": action,
            "audit_user": user,
            "audit_resource": resource,
            "audit_timestamp": datetime.utcnow().isoformat(),
            **kwargs
        }
        self._log(logging.INFO, f"AUDIT: {action} by {user} on {resource}", audit_data)


def decrypt_log_file(
    log_path: Path,
    private_key_path: Path,
    output_path: Optional[Path] = None
) -> Path:
    """
    Decrypt an encrypted log file.

    Args:
        log_path: Path to encrypted log file
        private_key_path: Path to private key
        output_path: Output path for decrypted logs

    Returns:
        Path to decrypted log file
    """
    config = LogEncryptionConfig(private_key_path=private_key_path)
    encryption = LogEncryption(config)
    encryption.load_private_key()

    output_path = output_path or log_path.with_suffix(".decrypted.log")

    with open(log_path, 'r') as f_in, open(output_path, 'w') as f_out:
        for line in f_in:
            line = line.strip()
            if line:
                try:
                    decrypted = encryption.decrypt(line)
                    if isinstance(decrypted, dict):
                        f_out.write(json.dumps(decrypted, indent=2) + "\n")
                    else:
                        f_out.write(decrypted + "\n")
                except Exception as e:
                    f_out.write(f"[DECRYPTION ERROR: {e}] {line}\n")

    return output_path


if __name__ == "__main__":
    # Demo/test
    import argparse

    parser = argparse.ArgumentParser(description="Encrypted Logging Utility")
    parser.add_argument("--generate-keys", action="store_true", help="Generate new keypair")
    parser.add_argument("--decrypt", type=str, help="Decrypt log file")
    parser.add_argument("--key", type=str, help="Private key path")
    parser.add_argument("--output", type=str, help="Output path")

    args = parser.parse_args()

    if args.generate_keys:
        encryption = LogEncryption()
        encryption.save_keypair(
            Path("logs/log_public.pem"),
            Path("logs/log_private.pem")
        )
        print("Keypair generated:")
        print("  Public key: logs/log_public.pem")
        print("  Private key: logs/log_private.pem")
        print("\nKEEP THE PRIVATE KEY SECURE!")

    elif args.decrypt:
        if not args.key:
            print("Error: --key required for decryption")
            sys.exit(1)

        output = decrypt_log_file(
            Path(args.decrypt),
            Path(args.key),
            Path(args.output) if args.output else None
        )
        print(f"Decrypted log written to: {output}")

    else:
        # Demo logging
        config = LogEncryptionConfig(
            log_dir=Path("logs"),
            enable_encryption=False  # Disable for demo
        )
        logger = EncryptedLogger("demo", config)

        logger.info("Application started")
        logger.debug("Debug message", debug_data="test")
        logger.audit("login", "user123", "/app/dashboard")
        logger.warning("Sensitive data accessed", patient_id="P12345")
        logger.error("Operation failed", error_code=500)
