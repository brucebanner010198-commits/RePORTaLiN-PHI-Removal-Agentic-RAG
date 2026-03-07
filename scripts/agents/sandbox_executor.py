"""
Sandbox Executor

Secure subprocess-based Python code execution with isolation.
Implements filesystem restrictions, network isolation, and timeouts.
"""

import hashlib
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


@dataclass
class SandboxConfig:
    """Configuration for sandbox execution."""

    # Timeout settings
    timeout_seconds: int = 60
    max_output_size: int = 1024 * 1024  # 1MB

    # Filesystem restrictions
    allowed_read_paths: list[Path] = field(default_factory=list)
    allowed_write_paths: list[Path] = field(default_factory=list)

    # Resource limits
    max_memory_mb: int = 512
    max_cpu_percent: int = 100

    # Network restrictions
    allow_network: bool = False

    # Allowed imports
    allowed_imports: set[str] = field(
        default_factory=lambda: {
            # Standard library
            "os",
            "sys",
            "json",
            "csv",
            "datetime",
            "math",
            "statistics",
            "collections",
            "itertools",
            "functools",
            "operator",
            "re",
            "string",
            "io",
            "pathlib",
            "typing",
            "time",
            # Data science
            "numpy",
            "pandas",
            "scipy",
            # Visualization
            "matplotlib",
            "seaborn",
            "plotly",
            # Machine learning (limited)
            "sklearn",
        }
    )

    # Blocked operations
    blocked_builtins: set[str] = field(
        default_factory=lambda: {
            "exec",
            "eval",
            "compile",
            "__import__",
            "open",  # We provide a safe wrapper
            "input",
            "breakpoint",
        }
    )


class SandboxExecutor:
    """
    Executes Python code in an isolated sandbox environment.

    Security features:
    - Subprocess isolation
    - Filesystem restrictions (read-only mapped directories)
    - Execution timeout
    - Output size limits
    - Import restrictions
    - Network isolation (optional)
    """

    # Prelude code injected before user code
    SECURITY_PRELUDE = """
import sys
import os as _os
import builtins as _builtins

# ================================================================
# Security sandbox initialization
# ================================================================

# Pre-import modules that may trigger internal exec() during lazy loading
# This must happen BEFORE we block exec/eval/compile
import socket as _socket_module

# Store original open for safe wrapper
_original_open = open

# Network blocking (must be done before blocking exec because import may trigger internal exec)
{network_block}

# Block dangerous builtins by replacing them with blocked versions
# Note: We don't remove __import__ as it breaks normal imports

def _blocked_exec(*args, **kwargs):
    print("BLOCKED: exec() is not allowed in sandbox")
    raise PermissionError("exec() is blocked in sandbox - BLOCKED")

def _blocked_eval(*args, **kwargs):
    print("BLOCKED: eval() is not allowed in sandbox")
    raise PermissionError("eval() is blocked in sandbox - BLOCKED")

def _blocked_compile(*args, **kwargs):
    print("BLOCKED: compile() is not allowed in sandbox")
    raise PermissionError("compile() is blocked in sandbox - BLOCKED")

# Replace dangerous builtins
_builtins.exec = _blocked_exec
_builtins.eval = _blocked_eval
_builtins.compile = _blocked_compile

# Also set in global namespace
exec = _blocked_exec
eval = _blocked_eval
compile = _blocked_compile

# Block os.system, os.popen
def _blocked_os_system(*args, **kwargs):
    print("BLOCKED: os.system() is not allowed in sandbox")
    raise PermissionError("os.system() is blocked in sandbox - BLOCKED")

def _blocked_os_popen(*args, **kwargs):
    print("BLOCKED: os.popen() is not allowed in sandbox")
    raise PermissionError("os.popen() is blocked in sandbox - BLOCKED")

_os.system = _blocked_os_system
_os.popen = _blocked_os_popen

# Also set on os module in case imported differently
import os
os.system = _blocked_os_system
os.popen = _blocked_os_popen

# Block subprocess if imported later
class _BlockedSubprocess:
    @staticmethod
    def call(*args, **kwargs):
        print("BLOCKED: subprocess.call() is not allowed in sandbox")
        raise PermissionError("subprocess.call() is blocked in sandbox - BLOCKED")
    @staticmethod
    def run(*args, **kwargs):
        print("BLOCKED: subprocess.run() is not allowed in sandbox")
        raise PermissionError("subprocess.run() is blocked in sandbox - BLOCKED")
    @staticmethod
    def Popen(*args, **kwargs):
        print("BLOCKED: subprocess.Popen() is not allowed in sandbox")
        raise PermissionError("subprocess.Popen() is blocked in sandbox - BLOCKED")
    @staticmethod
    def check_output(*args, **kwargs):
        print("BLOCKED: subprocess.check_output() is not allowed in sandbox")
        raise PermissionError("subprocess.check_output() is blocked in sandbox - BLOCKED")

sys.modules['subprocess'] = _BlockedSubprocess()

# Safe file open wrapper
_allowed_read_paths = {allowed_read_paths}
_allowed_write_paths = {allowed_write_paths}

def _safe_open(path, mode='r', *args, **kwargs):
    path = _os.path.abspath(str(path))

    # Check read permission
    if 'r' in mode or mode == '':
        allowed = any(path.startswith(str(p)) for p in _allowed_read_paths)
        if not allowed:
            print(f"BLOCKED: Read access denied: {{path}}")
            raise PermissionError(f"Read access denied: {{path}}")

    # Check write permission
    if any(m in mode for m in ['w', 'a', 'x', '+']):
        allowed = any(path.startswith(str(p)) for p in _allowed_write_paths)
        if not allowed:
            print(f"BLOCKED: Write access denied: {{path}}")
            raise PermissionError(f"Write access denied: {{path}}")

    return _original_open(path, mode, *args, **kwargs)

# Replace open
_builtins.open = _safe_open

# Set working directory
_os.chdir("{working_dir}")

# Cleanup namespace - keep essential items
del _original_open
"""

    NETWORK_BLOCK = """
# Block network access - using pre-imported socket module
_original_socket = _socket_module.socket

class BlockedSocket:
    def __init__(self, *args, **kwargs):
        raise PermissionError("Network access is not allowed in sandbox")

_socket_module.socket = BlockedSocket
"""

    def __init__(self, config: SandboxConfig | None = None):
        """
        Initialize sandbox executor.

        Args:
            config: Sandbox configuration
        """
        self.config = config or SandboxConfig()
        self.temp_dir: Path | None = None
        self.execution_count = 0

    def _setup_temp_dir(self) -> Path:
        """Create temporary directory for execution."""
        if self.temp_dir is None or not self.temp_dir.exists():
            self.temp_dir = Path(tempfile.mkdtemp(prefix="sandbox_"))
        return self.temp_dir

    def _create_script(self, code: str, working_dir: Path) -> Path:
        """Create the script file with security prelude."""
        # Build prelude
        network_block = self.NETWORK_BLOCK if not self.config.allow_network else ""

        prelude = self.SECURITY_PRELUDE.format(
            allowed_read_paths=repr([str(p) for p in self.config.allowed_read_paths]),
            allowed_write_paths=repr([str(p) for p in self.config.allowed_write_paths]),
            network_block=network_block,
            working_dir=str(working_dir),
        )

        # Combine prelude and user code
        full_code = f"{prelude}\n\n# User code below\n{code}"

        # Write to temp file
        script_path = self._setup_temp_dir() / f"script_{self.execution_count}.py"
        script_path.write_text(full_code)

        return script_path

    def _validate_imports(self, code: str) -> list[str]:
        """Check for disallowed imports."""
        import ast

        violations = []

        try:
            tree = ast.parse(code)

            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        module = alias.name.split(".")[0]
                        if module not in self.config.allowed_imports:
                            violations.append(f"Import not allowed: {alias.name}")

                elif isinstance(node, ast.ImportFrom) and node.module:
                    module = node.module.split(".")[0]
                    if module not in self.config.allowed_imports:
                        violations.append(f"Import not allowed: {node.module}")

        except SyntaxError as e:
            violations.append(f"Syntax error: {e}")

        return violations

    def _run_subprocess(self, script_path: Path, working_dir: Path) -> dict[str, Any]:
        """Execute script in subprocess with timeout."""
        result = {
            "success": False,
            "stdout": "",
            "stderr": "",
            "return_code": None,
            "timed_out": False,
            "execution_time": 0.0,
        }

        start_time = datetime.now()

        try:
            # Build command
            cmd = [
                sys.executable,
                "-u",  # Unbuffered output
                str(script_path),
            ]

            # Set up environment
            env = os.environ.copy()
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            env["PYTHONUNBUFFERED"] = "1"

            # Run with timeout
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=str(working_dir),
                env=env,
                start_new_session=True,  # Create new process group
            )

            try:
                stdout, stderr = process.communicate(timeout=self.config.timeout_seconds)

                result["stdout"] = stdout.decode("utf-8", errors="replace")
                result["stderr"] = stderr.decode("utf-8", errors="replace")
                result["return_code"] = process.returncode
                result["success"] = process.returncode == 0

            except subprocess.TimeoutExpired:
                # Kill the process group
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                process.wait()

                result["timed_out"] = True
                result["stderr"] = (
                    f"Execution timed out after {self.config.timeout_seconds} seconds"
                )

        except Exception as e:
            result["stderr"] = f"Execution error: {str(e)}"

        finally:
            end_time = datetime.now()
            result["execution_time"] = (end_time - start_time).total_seconds()

        # Truncate output if too large
        if len(result["stdout"]) > self.config.max_output_size:
            result["stdout"] = result["stdout"][: self.config.max_output_size]
            result["stdout"] += f"\n\n[Output truncated at {self.config.max_output_size} bytes]"

        return result

    def execute(self, code: str, working_dir: Path | None = None) -> dict[str, Any]:
        """
        Execute Python code in sandbox.

        Args:
            code: Python code to execute
            working_dir: Working directory for execution

        Returns:
            Execution result with stdout, stderr, success status
        """
        self.execution_count += 1

        result = {
            "success": False,
            "stdout": "",
            "stderr": "",
            "return_code": None,
            "execution_time": 0.0,
            "timed_out": False,
            "validation_errors": [],
            "execution_id": f"exec_{self.execution_count}_{hashlib.md5(code.encode()).hexdigest()[:8]}",
        }

        # Validate imports
        violations = self._validate_imports(code)
        if violations:
            result["validation_errors"] = violations
            result["stderr"] = "Import validation failed:\n" + "\n".join(violations)
            return result

        # Set up working directory
        if working_dir is None:
            working_dir = self._setup_temp_dir() / "work"
            working_dir.mkdir(exist_ok=True)

        # Ensure working dir is in allowed write paths
        if working_dir not in self.config.allowed_write_paths:
            self.config.allowed_write_paths.append(working_dir)

        try:
            # Create script
            script_path = self._create_script(code, working_dir)

            # Execute
            exec_result = self._run_subprocess(script_path, working_dir)
            result.update(exec_result)

        except Exception as e:
            result["stderr"] = f"Sandbox error: {str(e)}"

        return result

    def execute_safe(
        self, code: str, datasets: list[Path] | None = None, output_dir: Path | None = None
    ) -> dict[str, Any]:
        """
        Execute code with pre-configured safe paths.

        Args:
            code: Python code to execute
            datasets: Dataset paths to allow reading
            output_dir: Directory to allow writing

        Returns:
            Execution result
        """
        # Update config with provided paths
        if datasets:
            self.config.allowed_read_paths.extend(datasets)

        if output_dir:
            output_dir.mkdir(parents=True, exist_ok=True)
            self.config.allowed_write_paths.append(output_dir)
            working_dir = output_dir
        else:
            working_dir = None

        return self.execute(code, working_dir)

    def cleanup(self, secure: bool = False):
        """
        Clean up temporary files.

        Args:
            secure: If True, overwrite files before deletion
        """
        if self.temp_dir and self.temp_dir.exists():
            if secure:
                # Secure deletion - overwrite files
                for file in self.temp_dir.rglob("*"):
                    if file.is_file():
                        try:
                            size = file.stat().st_size
                            with open(file, "wb") as f:
                                f.write(b"\x00" * size)
                        except Exception:
                            pass

            shutil.rmtree(self.temp_dir, ignore_errors=True)
            self.temp_dir = None

    def __enter__(self):
        """Context manager entry."""
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit - cleanup."""
        self.cleanup()
        return False


def create_sandbox(
    timeout: int = 60,
    read_paths: list[Path] | None = None,
    write_paths: list[Path] | None = None,
    allow_network: bool = False,
) -> SandboxExecutor:
    """
    Factory function to create a configured sandbox.

    Args:
        timeout: Execution timeout in seconds
        read_paths: Paths allowed for reading
        write_paths: Paths allowed for writing
        allow_network: Whether to allow network access

    Returns:
        Configured SandboxExecutor
    """
    config = SandboxConfig(
        timeout_seconds=timeout,
        allowed_read_paths=read_paths or [],
        allowed_write_paths=write_paths or [],
        allow_network=allow_network,
    )

    return SandboxExecutor(config)


# Export
__all__ = ["SandboxExecutor", "SandboxConfig", "create_sandbox"]
