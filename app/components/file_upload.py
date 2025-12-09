"""
File Upload Component

BYO-Data upload and validation for RePORTaLiN.
Supports multiple file formats with validation and preview.
"""

import streamlit as st
from pathlib import Path
import sys
import tempfile
import shutil
from datetime import datetime
from typing import Optional, Dict, Any, List, Tuple, Union
import hashlib
import re

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# Try to import pandas for data validation
try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False


# Supported file types with validation rules
SUPPORTED_FILE_TYPES = {
    "pdf": {
        "extensions": [".pdf"],
        "mime_types": ["application/pdf"],
        "max_size_mb": 50,
        "description": "PDF documents (forms, protocols, SOPs)",
        "icon": "📄"
    },
    "excel": {
        "extensions": [".xlsx", ".xls"],
        "mime_types": [
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.ms-excel"
        ],
        "max_size_mb": 100,
        "description": "Excel spreadsheets (data exports, datasets)",
        "icon": "📊"
    },
    "csv": {
        "extensions": [".csv", ".tsv"],
        "mime_types": ["text/csv", "text/tab-separated-values"],
        "max_size_mb": 100,
        "description": "CSV/TSV files (tabular data)",
        "icon": "📋"
    },
    "json": {
        "extensions": [".json", ".jsonl"],
        "mime_types": ["application/json", "application/jsonlines"],
        "max_size_mb": 50,
        "description": "JSON files (structured data, configs)",
        "icon": "🔧"
    },
    "text": {
        "extensions": [".txt", ".md", ".rst"],
        "mime_types": ["text/plain", "text/markdown"],
        "max_size_mb": 10,
        "description": "Text files (notes, documentation)",
        "icon": "📝"
    }
}

# Restricted filenames/patterns for security
BLOCKED_PATTERNS = [
    r".*\.exe$",
    r".*\.dll$",
    r".*\.sh$",
    r".*\.bat$",
    r".*\.cmd$",
    r".*\.ps1$",
    r"^\.",  # Hidden files
    r"__pycache__",
]


class FileUploadManager:
    """
    Manages file uploads with validation and organization.

    Features:
    - File type validation
    - Size limits enforcement
    - Content validation (for tabular data)
    - SHA-256 checksums
    - Organized storage
    """

    def __init__(self, base_path: Optional[Path] = None):
        """
        Initialize file upload manager.

        Args:
            base_path: Base directory for uploaded files
        """
        self.base_path = base_path or Path(tempfile.mkdtemp(prefix="reportalin_uploads_"))
        self.base_path.mkdir(parents=True, exist_ok=True)

        # Create subdirectories by type
        self.paths = {
            "pdf": self.base_path / "pdfs",
            "excel": self.base_path / "data",
            "csv": self.base_path / "data",
            "json": self.base_path / "json",
            "text": self.base_path / "text",
        }

        for path in self.paths.values():
            path.mkdir(exist_ok=True)

    def validate_filename(self, filename: str) -> Tuple[bool, Optional[str]]:
        """
        Validate filename for security.

        Args:
            filename: Name to validate

        Returns:
            Tuple of (is_valid, error_message)
        """
        for pattern in BLOCKED_PATTERNS:
            if re.match(pattern, filename, re.IGNORECASE):
                return False, f"Blocked filename pattern: {pattern}"

        # Check for path traversal
        if ".." in filename or filename.startswith("/"):
            return False, "Invalid filename (path traversal detected)"

        return True, None

    def get_file_type(self, filename: str) -> Optional[str]:
        """
        Determine file type from filename.

        Args:
            filename: File name

        Returns:
            File type key or None if unsupported
        """
        ext = Path(filename).suffix.lower()

        for file_type, config in SUPPORTED_FILE_TYPES.items():
            if ext in config["extensions"]:
                return file_type

        return None

    def validate_file_size(self, file_type: str, size_bytes: int) -> Tuple[bool, Optional[str]]:
        """
        Validate file size against limits.

        Args:
            file_type: Type of file
            size_bytes: Size in bytes

        Returns:
            Tuple of (is_valid, error_message)
        """
        max_size_mb = SUPPORTED_FILE_TYPES.get(file_type, {}).get("max_size_mb", 50)
        max_size_bytes = max_size_mb * 1024 * 1024

        if size_bytes > max_size_bytes:
            return False, f"File too large ({size_bytes / 1024 / 1024:.1f}MB). Max: {max_size_mb}MB"

        return True, None

    def compute_checksum(self, content: bytes) -> str:
        """Compute SHA-256 checksum."""
        return hashlib.sha256(content).hexdigest()

    def validate_tabular_content(self, file_path: Path, file_type: str) -> Dict[str, Any]:
        """
        Validate tabular data content.

        Args:
            file_path: Path to file
            file_type: Type of file

        Returns:
            Validation result with stats
        """
        if not PANDAS_AVAILABLE:
            return {"valid": True, "warning": "Pandas not available for content validation"}

        try:
            if file_type == "csv":
                df = pd.read_csv(file_path, nrows=100)  # Sample for validation
            elif file_type == "excel":
                df = pd.read_excel(file_path, nrows=100)
            else:
                return {"valid": True}

            return {
                "valid": True,
                "rows_sampled": len(df),
                "columns": list(df.columns),
                "dtypes": {col: str(dtype) for col, dtype in df.dtypes.items()},
                "null_counts": df.isnull().sum().to_dict()
            }

        except Exception as e:
            return {"valid": False, "error": str(e)}

    def save_file(
        self,
        filename: str,
        content: bytes,
        validate: bool = True
    ) -> Dict[str, Any]:
        """
        Save an uploaded file.

        Args:
            filename: Original filename
            content: File content bytes
            validate: Whether to validate content

        Returns:
            Upload result with metadata
        """
        result = {
            "success": False,
            "filename": filename,
            "timestamp": datetime.now().isoformat()
        }

        # Validate filename
        is_valid, error = self.validate_filename(filename)
        if not is_valid:
            result["error"] = error
            return result

        # Get file type
        file_type = self.get_file_type(filename)
        if file_type is None:
            result["error"] = f"Unsupported file type: {Path(filename).suffix}"
            return result

        result["file_type"] = file_type

        # Validate size
        is_valid, error = self.validate_file_size(file_type, len(content))
        if not is_valid:
            result["error"] = error
            return result

        # Compute checksum
        checksum = self.compute_checksum(content)
        result["checksum"] = checksum
        result["size_bytes"] = len(content)

        # Save file
        dest_dir = self.paths.get(file_type, self.base_path)
        dest_path = dest_dir / filename

        # Handle duplicate filenames
        if dest_path.exists():
            stem = dest_path.stem
            suffix = dest_path.suffix
            counter = 1
            while dest_path.exists():
                dest_path = dest_dir / f"{stem}_{counter}{suffix}"
                counter += 1

        try:
            with open(dest_path, "wb") as f:
                f.write(content)

            result["path"] = str(dest_path)
            result["saved_filename"] = dest_path.name
            result["success"] = True

            # Validate content if tabular
            if validate and file_type in ["csv", "excel"]:
                validation = self.validate_tabular_content(dest_path, file_type)
                result["validation"] = validation
                if not validation.get("valid", True):
                    result["warning"] = validation.get("error", "Content validation failed")

        except Exception as e:
            result["error"] = f"Failed to save file: {str(e)}"

        return result

    def list_files(self, file_type: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        List uploaded files.

        Args:
            file_type: Optional type filter

        Returns:
            List of file metadata
        """
        files = []

        paths_to_check = [self.paths[file_type]] if file_type else self.paths.values()

        for path in paths_to_check:
            if not path.exists():
                continue

            for file_path in path.iterdir():
                if file_path.is_file():
                    ft = self.get_file_type(file_path.name)
                    files.append({
                        "name": file_path.name,
                        "path": str(file_path),
                        "type": ft,
                        "size_bytes": file_path.stat().st_size,
                        "modified": datetime.fromtimestamp(
                            file_path.stat().st_mtime
                        ).isoformat()
                    })

        return files

    def delete_file(self, path: Union[str, Path]) -> bool:
        """
        Delete an uploaded file.

        Args:
            path: File path to delete

        Returns:
            True if deleted successfully
        """
        file_path = Path(path)

        # Security check - must be within base path
        try:
            file_path.resolve().relative_to(self.base_path.resolve())
        except ValueError:
            return False

        if file_path.exists():
            file_path.unlink()
            return True

        return False

    def cleanup(self):
        """Remove all uploaded files."""
        if self.base_path.exists():
            shutil.rmtree(self.base_path)


# Global upload manager
_upload_manager: Optional[FileUploadManager] = None


def get_upload_manager(base_path: Optional[Path] = None) -> FileUploadManager:
    """Get or create file upload manager."""
    global _upload_manager

    if _upload_manager is None or base_path is not None:
        _upload_manager = FileUploadManager(base_path)

    return _upload_manager


def render_file_uploader(
    key: str = "file_uploader",
    file_types: Optional[List[str]] = None,
    multiple: bool = True,
    label: str = "Upload Files",
    help_text: Optional[str] = None
) -> List[Dict[str, Any]]:
    """
    Render file upload widget with validation.

    Args:
        key: Widget key
        file_types: List of allowed file types (pdf, excel, csv, json, text)
        multiple: Allow multiple files
        label: Widget label
        help_text: Help text to display

    Returns:
        List of uploaded file results
    """
    # Build allowed extensions
    allowed_extensions = []
    if file_types is None:
        file_types = list(SUPPORTED_FILE_TYPES.keys())

    for ft in file_types:
        if ft in SUPPORTED_FILE_TYPES:
            allowed_extensions.extend(SUPPORTED_FILE_TYPES[ft]["extensions"])

    # Display supported types
    if help_text is None:
        type_descs = [
            f"{SUPPORTED_FILE_TYPES[ft]['icon']} {SUPPORTED_FILE_TYPES[ft]['description']}"
            for ft in file_types
            if ft in SUPPORTED_FILE_TYPES
        ]
        help_text = "Supported: " + " | ".join(type_descs)

    st.markdown(f"**{label}**")
    st.caption(help_text)

    # File uploader
    uploaded_files = st.file_uploader(
        label,
        type=[ext.lstrip(".") for ext in allowed_extensions],
        accept_multiple_files=multiple,
        key=key,
        label_visibility="collapsed"
    )

    results = []

    if uploaded_files:
        if not isinstance(uploaded_files, list):
            uploaded_files = [uploaded_files]

        manager = get_upload_manager()

        for uploaded_file in uploaded_files:
            content = uploaded_file.read()
            result = manager.save_file(uploaded_file.name, content)
            results.append(result)

            # Display result
            if result["success"]:
                st.success(f"✅ {uploaded_file.name} uploaded successfully")

                # Show validation info for tabular data
                if "validation" in result and result["validation"].get("valid"):
                    cols = result["validation"].get("columns", [])
                    if cols:
                        with st.expander(f"Preview: {len(cols)} columns"):
                            st.write(cols[:20])  # Show first 20 columns
            else:
                st.error(f"❌ {uploaded_file.name}: {result.get('error', 'Unknown error')}")

    return results


def render_file_browser(file_type: Optional[str] = None):
    """
    Render file browser for uploaded files.

    Args:
        file_type: Optional type filter
    """
    manager = get_upload_manager()
    files = manager.list_files(file_type)

    if not files:
        st.info("No files uploaded yet.")
        return

    st.markdown(f"**Uploaded Files** ({len(files)})")

    for file_info in files:
        ft = file_info["type"]
        icon = SUPPORTED_FILE_TYPES.get(ft, {}).get("icon", "📁")
        size_kb = file_info["size_bytes"] / 1024

        col1, col2, col3 = st.columns([3, 1, 1])

        with col1:
            st.markdown(f"{icon} **{file_info['name']}**")

        with col2:
            st.caption(f"{size_kb:.1f} KB")

        with col3:
            if st.button("🗑️", key=f"delete_{file_info['path']}"):
                if manager.delete_file(file_info["path"]):
                    st.success("Deleted")
                    st.rerun()


def render_supported_types():
    """Render supported file types information."""
    st.markdown("### Supported File Types")

    for file_type, config in SUPPORTED_FILE_TYPES.items():
        st.markdown(
            f"{config['icon']} **{file_type.upper()}**: "
            f"{config['description']} "
            f"(max {config['max_size_mb']}MB)"
        )
        st.caption(f"Extensions: {', '.join(config['extensions'])}")


# Export public interface
__all__ = [
    "FileUploadManager",
    "SUPPORTED_FILE_TYPES",
    "get_upload_manager",
    "render_file_uploader",
    "render_file_browser",
    "render_supported_types"
]
