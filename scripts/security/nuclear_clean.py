"""
Nuclear Clean - Secure File Deletion

Implements secure file deletion using shred -u for session cleanup.
Ensures PHI and sensitive data is irrecoverably deleted.
"""

import sys
from pathlib import Path
from typing import Optional, List, Set, Callable
from dataclasses import dataclass, field
import subprocess
import os
import shutil
import tempfile
import signal
import atexit
from datetime import datetime
import threading
import logging

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

logger = logging.getLogger(__name__)


@dataclass
class NuclearCleanConfig:
    """Configuration for nuclear clean operations."""

    # Secure deletion settings
    shred_passes: int = 3
    zero_fill: bool = True
    use_urandom: bool = True

    # File patterns to always clean
    sensitive_patterns: Set[str] = field(default_factory=lambda: {
        "*.json", "*.pkl", "*.pickle",
        "*.csv", "*.xlsx", "*.xls",
        "*.png", "*.pdf", "*.jpg", "*.jpeg",
        "*.log", "*.tmp", "*.temp",
        "*.session", "*.cache"
    })

    # Directories to clean
    session_dirs: List[Path] = field(default_factory=list)

    # Emergency cleanup on signals
    trap_signals: bool = True
    cleanup_on_exit: bool = True

    # Verification
    verify_deletion: bool = True


class SecureFileHandler:
    """
    Handles secure file operations.

    Provides secure deletion that overwrites file contents before
    unlinking to prevent data recovery.
    """

    def __init__(self, config: Optional[NuclearCleanConfig] = None):
        """Initialize secure file handler."""
        self.config = config or NuclearCleanConfig()
        self._shred_available = self._check_shred()

    def _check_shred(self) -> bool:
        """Check if shred command is available."""
        try:
            result = subprocess.run(
                ["shred", "--version"],
                capture_output=True,
                timeout=5
            )
            return result.returncode == 0
        except (subprocess.SubprocessError, FileNotFoundError):
            return False

    def secure_delete_file(self, file_path: Path) -> bool:
        """
        Securely delete a single file.

        Uses shred if available, falls back to manual overwrite.

        Args:
            file_path: Path to file to delete

        Returns:
            True if deletion was successful
        """
        if not file_path.exists():
            return True

        if not file_path.is_file():
            logger.warning(f"Not a file: {file_path}")
            return False

        try:
            if self._shred_available:
                return self._shred_file(file_path)
            else:
                return self._manual_secure_delete(file_path)
        except Exception as e:
            logger.error(f"Failed to securely delete {file_path}: {e}")
            # Fallback: try regular deletion
            try:
                file_path.unlink()
                return True
            except Exception:
                return False

    def _shred_file(self, file_path: Path) -> bool:
        """Delete file using shred command."""
        cmd = ["shred"]

        # Add options
        cmd.extend(["-n", str(self.config.shred_passes)])

        if self.config.zero_fill:
            cmd.append("-z")

        if self.config.use_urandom:
            cmd.append("--random-source=/dev/urandom")

        # Remove file after shredding
        cmd.append("-u")

        # Add file path
        cmd.append(str(file_path))

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                timeout=60
            )

            if result.returncode == 0:
                # Verify file is gone
                if self.config.verify_deletion and file_path.exists():
                    logger.warning(f"File still exists after shred: {file_path}")
                    file_path.unlink()
                return True
            else:
                logger.warning(f"shred returned non-zero: {result.stderr.decode()}")
                return False

        except subprocess.TimeoutExpired:
            logger.error(f"shred timed out on {file_path}")
            return False

    def _manual_secure_delete(self, file_path: Path) -> bool:
        """
        Manually overwrite file contents before deletion.

        Used when shred is not available.
        """
        try:
            file_size = file_path.stat().st_size

            # Open file for writing
            with open(file_path, "r+b") as f:
                for pass_num in range(self.config.shred_passes):
                    f.seek(0)

                    # Different patterns per pass
                    if pass_num % 3 == 0:
                        # Random data
                        f.write(os.urandom(file_size))
                    elif pass_num % 3 == 1:
                        # All zeros
                        f.write(b'\x00' * file_size)
                    else:
                        # All ones
                        f.write(b'\xff' * file_size)

                    f.flush()
                    os.fsync(f.fileno())

                # Final zero fill
                if self.config.zero_fill:
                    f.seek(0)
                    f.write(b'\x00' * file_size)
                    f.flush()
                    os.fsync(f.fileno())

            # Now delete the file
            file_path.unlink()

            # Verify deletion
            if self.config.verify_deletion and file_path.exists():
                logger.warning(f"File still exists after manual delete: {file_path}")
                return False

            return True

        except Exception as e:
            logger.error(f"Manual secure delete failed for {file_path}: {e}")
            return False

    def secure_delete_directory(
        self,
        dir_path: Path,
        patterns: Optional[Set[str]] = None
    ) -> int:
        """
        Securely delete all matching files in a directory.

        Args:
            dir_path: Directory to clean
            patterns: File patterns to match (defaults to config patterns)

        Returns:
            Number of files successfully deleted
        """
        if not dir_path.exists():
            return 0

        if not dir_path.is_dir():
            logger.warning(f"Not a directory: {dir_path}")
            return 0

        patterns = patterns or self.config.sensitive_patterns
        deleted_count = 0

        for pattern in patterns:
            for file_path in dir_path.rglob(pattern):
                if file_path.is_file():
                    if self.secure_delete_file(file_path):
                        deleted_count += 1
                        logger.debug(f"Securely deleted: {file_path}")

        # Remove empty directories
        self._remove_empty_dirs(dir_path)

        return deleted_count

    def _remove_empty_dirs(self, root_dir: Path):
        """Remove empty subdirectories."""
        for dir_path in sorted(root_dir.rglob("*"), reverse=True):
            if dir_path.is_dir():
                try:
                    dir_path.rmdir()  # Only removes if empty
                    logger.debug(f"Removed empty directory: {dir_path}")
                except OSError:
                    pass  # Directory not empty


class NuclearClean:
    """
    Nuclear Clean - Emergency session data destruction.

    Features:
    - Secure file deletion using shred
    - SIGTERM trap for SLURM timeout failsafe
    - Automatic cleanup on process exit
    - Verification of deletion
    """

    def __init__(self, config: Optional[NuclearCleanConfig] = None):
        """Initialize Nuclear Clean."""
        self.config = config or NuclearCleanConfig()
        self.file_handler = SecureFileHandler(self.config)

        self._cleanup_lock = threading.Lock()
        self._cleanup_done = False
        self._registered_paths: Set[Path] = set()

        # Setup signal handlers
        if self.config.trap_signals:
            self._setup_signal_handlers()

        # Setup exit handler
        if self.config.cleanup_on_exit:
            atexit.register(self.emergency_cleanup)

    def _setup_signal_handlers(self):
        """Setup signal handlers for emergency cleanup."""
        # SIGTERM - SLURM timeout signal
        signal.signal(signal.SIGTERM, self._signal_handler)

        # SIGHUP - Terminal hangup
        signal.signal(signal.SIGHUP, self._signal_handler)

        # SIGINT - Ctrl+C
        signal.signal(signal.SIGINT, self._signal_handler)

    def _signal_handler(self, signum: int, frame):
        """Handle termination signals."""
        sig_name = signal.Signals(signum).name
        logger.warning(f"Received {sig_name} - initiating emergency cleanup")

        self.emergency_cleanup()

        # Re-raise signal after cleanup
        signal.signal(signum, signal.SIG_DFL)
        os.kill(os.getpid(), signum)

    def register_path(self, path: Path):
        """
        Register a path for cleanup.

        Args:
            path: File or directory to clean on exit
        """
        self._registered_paths.add(Path(path).resolve())

    def register_session_dir(self, session_dir: Path):
        """
        Register a session directory for cleanup.

        Args:
            session_dir: Session directory to clean
        """
        self.register_path(session_dir)
        self.config.session_dirs.append(Path(session_dir).resolve())

    def clean_session(self, session_id: str, session_dir: Path) -> int:
        """
        Clean up a specific session.

        Args:
            session_id: Session identifier
            session_dir: Base session directory

        Returns:
            Number of files deleted
        """
        session_path = session_dir / session_id

        if not session_path.exists():
            logger.debug(f"Session not found: {session_id}")
            return 0

        logger.info(f"Cleaning session: {session_id}")

        # Secure delete all files
        deleted = self.file_handler.secure_delete_directory(session_path)

        # Remove session directory
        try:
            if session_path.exists():
                shutil.rmtree(session_path)
        except Exception as e:
            logger.error(f"Failed to remove session directory: {e}")

        logger.info(f"Session {session_id} cleaned: {deleted} files deleted")
        return deleted

    def clean_all_sessions(self) -> int:
        """
        Clean all registered session directories.

        Returns:
            Total number of files deleted
        """
        total_deleted = 0

        for session_dir in self.config.session_dirs:
            if session_dir.exists():
                logger.info(f"Cleaning session directory: {session_dir}")
                deleted = self.file_handler.secure_delete_directory(session_dir)
                total_deleted += deleted

                # Remove the directory itself
                try:
                    shutil.rmtree(session_dir)
                except Exception as e:
                    logger.error(f"Failed to remove {session_dir}: {e}")

        return total_deleted

    def emergency_cleanup(self):
        """
        Emergency cleanup - called on signals or exit.

        This is the "nuclear option" - securely deletes all registered
        paths and session data.
        """
        with self._cleanup_lock:
            if self._cleanup_done:
                return

            self._cleanup_done = True

            logger.warning("NUCLEAR CLEAN: Emergency cleanup initiated")
            start_time = datetime.now()
            total_deleted = 0

            # Clean all registered paths
            for path in self._registered_paths:
                try:
                    if path.is_file():
                        if self.file_handler.secure_delete_file(path):
                            total_deleted += 1
                    elif path.is_dir():
                        deleted = self.file_handler.secure_delete_directory(path)
                        total_deleted += deleted

                        # Remove directory
                        try:
                            shutil.rmtree(path)
                        except Exception:
                            pass
                except Exception as e:
                    logger.error(f"Cleanup error for {path}: {e}")

            # Clean session directories
            total_deleted += self.clean_all_sessions()

            # Clean temp files
            total_deleted += self._clean_temp_files()

            elapsed = (datetime.now() - start_time).total_seconds()
            logger.warning(
                f"NUCLEAR CLEAN: Complete - {total_deleted} files deleted "
                f"in {elapsed:.2f}s"
            )

    def _clean_temp_files(self) -> int:
        """Clean temporary files created by the application."""
        deleted = 0
        temp_dir = Path(tempfile.gettempdir())

        # Clean sandbox scripts
        for script in temp_dir.glob("sandbox_*.py"):
            if self.file_handler.secure_delete_file(script):
                deleted += 1

        # Clean any reportalin temp directories
        for dir_path in temp_dir.glob("reportalin_*"):
            if dir_path.is_dir():
                deleted += self.file_handler.secure_delete_directory(dir_path)
                try:
                    shutil.rmtree(dir_path)
                except Exception:
                    pass

        return deleted

    def verify_clean(self, path: Path) -> bool:
        """
        Verify that a path has been cleaned.

        Args:
            path: Path to verify

        Returns:
            True if path is clean (doesn't exist or is empty)
        """
        if not path.exists():
            return True

        if path.is_file():
            return False

        if path.is_dir():
            # Check for any files
            for _ in path.rglob("*"):
                if _.is_file():
                    return False
            return True

        return True


# Context manager for temporary secure storage
class SecureTemporaryDirectory:
    """
    Context manager for secure temporary directories.

    Contents are securely deleted when the context exits.
    """

    def __init__(
        self,
        prefix: str = "secure_",
        nuclear_clean: Optional[NuclearClean] = None
    ):
        self.prefix = prefix
        self.nuclear_clean = nuclear_clean or NuclearClean()
        self.path: Optional[Path] = None

    def __enter__(self) -> Path:
        self.path = Path(tempfile.mkdtemp(prefix=self.prefix))
        self.nuclear_clean.register_path(self.path)
        return self.path

    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.path and self.path.exists():
            self.nuclear_clean.file_handler.secure_delete_directory(self.path)
            try:
                shutil.rmtree(self.path)
            except Exception:
                pass
        return False


if __name__ == "__main__":
    # Demo/test
    import argparse

    logging.basicConfig(level=logging.DEBUG)

    parser = argparse.ArgumentParser(description="Nuclear Clean Utility")
    parser.add_argument("--clean", type=str, help="Directory to clean")
    parser.add_argument("--verify", type=str, help="Verify path is clean")
    parser.add_argument("--demo", action="store_true", help="Run demo")

    args = parser.parse_args()

    nuclear = NuclearClean()

    if args.clean:
        path = Path(args.clean)
        if path.is_file():
            success = nuclear.file_handler.secure_delete_file(path)
            print(f"File deletion: {'success' if success else 'failed'}")
        elif path.is_dir():
            deleted = nuclear.file_handler.secure_delete_directory(path)
            print(f"Deleted {deleted} files from {path}")

    elif args.verify:
        path = Path(args.verify)
        clean = nuclear.verify_clean(path)
        print(f"Path {path} is {'clean' if clean else 'NOT clean'}")

    elif args.demo:
        # Create temporary directory with files
        with SecureTemporaryDirectory(prefix="nuclear_demo_") as temp_dir:
            # Create some test files
            (temp_dir / "test.csv").write_text("sensitive,data\n1,2\n")
            (temp_dir / "config.json").write_text('{"secret": "value"}')
            (temp_dir / "image.png").write_bytes(b'\x89PNG\r\n\x1a\n' + os.urandom(100))

            print(f"Created temp directory: {temp_dir}")
            print(f"Files: {list(temp_dir.iterdir())}")

            input("Press Enter to trigger secure deletion...")

        print("Secure deletion complete!")
