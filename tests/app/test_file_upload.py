"""
Tests for File Upload Component

Tests for app/components/file_upload.py
"""

import pytest
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import tempfile
import shutil

# Add project root to path
PROJECT_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


class TestFileUploadManager:
    """Tests for FileUploadManager class."""

    def test_init_creates_directories(self):
        """Test that initialization creates required directories."""
        from app.components.file_upload import FileUploadManager

        temp_dir = Path(tempfile.mkdtemp())

        try:
            manager = FileUploadManager(temp_dir)

            assert (temp_dir / "pdfs").exists()
            assert (temp_dir / "data").exists()
            assert (temp_dir / "json").exists()
            assert (temp_dir / "text").exists()
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_validate_filename_valid(self):
        """Test validation of valid filenames."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            is_valid, error = manager.validate_filename("data.xlsx")
            assert is_valid is True
            assert error is None

            is_valid, error = manager.validate_filename("my-file_v2.pdf")
            assert is_valid is True
        finally:
            manager.cleanup()

    def test_validate_filename_blocked(self):
        """Test validation blocks dangerous filenames."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            # Executable files
            is_valid, error = manager.validate_filename("script.exe")
            assert is_valid is False
            assert error is not None

            # Hidden files
            is_valid, error = manager.validate_filename(".hidden")
            assert is_valid is False

            # Path traversal
            is_valid, error = manager.validate_filename("../etc/passwd")
            assert is_valid is False
        finally:
            manager.cleanup()

    def test_get_file_type(self):
        """Test file type detection."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            assert manager.get_file_type("document.pdf") == "pdf"
            assert manager.get_file_type("data.xlsx") == "excel"
            assert manager.get_file_type("data.xls") == "excel"
            assert manager.get_file_type("data.csv") == "csv"
            assert manager.get_file_type("data.tsv") == "csv"
            assert manager.get_file_type("config.json") == "json"
            assert manager.get_file_type("notes.txt") == "text"
            assert manager.get_file_type("readme.md") == "text"
            assert manager.get_file_type("unknown.xyz") is None
        finally:
            manager.cleanup()

    def test_validate_file_size_valid(self):
        """Test file size validation for valid sizes."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            # 1MB file for PDF (max 50MB)
            is_valid, error = manager.validate_file_size("pdf", 1 * 1024 * 1024)
            assert is_valid is True

            # 50MB file for PDF (exactly at limit)
            is_valid, error = manager.validate_file_size("pdf", 50 * 1024 * 1024)
            assert is_valid is True
        finally:
            manager.cleanup()

    def test_validate_file_size_too_large(self):
        """Test file size validation rejects large files."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            # 51MB file for PDF (max 50MB)
            is_valid, error = manager.validate_file_size("pdf", 51 * 1024 * 1024)
            assert is_valid is False
            assert "too large" in error.lower()
        finally:
            manager.cleanup()

    def test_compute_checksum(self):
        """Test SHA-256 checksum computation."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            content = b"test content"
            checksum = manager.compute_checksum(content)

            assert len(checksum) == 64  # SHA-256 hex length
            assert checksum.isalnum()

            # Same content should produce same checksum
            checksum2 = manager.compute_checksum(content)
            assert checksum == checksum2

            # Different content should produce different checksum
            checksum3 = manager.compute_checksum(b"different content")
            assert checksum != checksum3
        finally:
            manager.cleanup()

    def test_save_file_success(self):
        """Test successful file save."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            content = b"sample text content"
            result = manager.save_file("test.txt", content)

            assert result["success"] is True
            assert result["file_type"] == "text"
            assert result["checksum"] is not None
            assert result["size_bytes"] == len(content)
            assert Path(result["path"]).exists()
        finally:
            manager.cleanup()

    def test_save_file_unsupported_type(self):
        """Test save fails for unsupported file types."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            result = manager.save_file("script.py", b"print('hello')")

            assert result["success"] is False
            assert "unsupported" in result["error"].lower()
        finally:
            manager.cleanup()

    def test_save_file_duplicate_name(self):
        """Test saving files with duplicate names."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            # Save first file
            result1 = manager.save_file("data.txt", b"first content")
            assert result1["success"] is True

            # Save second file with same name
            result2 = manager.save_file("data.txt", b"second content")
            assert result2["success"] is True

            # Should have different saved filenames
            assert result1["saved_filename"] != result2["saved_filename"]
        finally:
            manager.cleanup()

    def test_list_files(self):
        """Test listing uploaded files."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            # Save some files
            manager.save_file("doc1.txt", b"content 1")
            manager.save_file("doc2.txt", b"content 2")
            manager.save_file("config.json", b'{"key": "value"}')

            # List all files
            files = manager.list_files()
            assert len(files) == 3

            # List by type
            text_files = manager.list_files("text")
            assert len(text_files) == 2

            json_files = manager.list_files("json")
            assert len(json_files) == 1
        finally:
            manager.cleanup()

    def test_delete_file(self):
        """Test deleting a file."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            # Save a file
            result = manager.save_file("to_delete.txt", b"delete me")
            assert result["success"] is True

            file_path = result["path"]
            assert Path(file_path).exists()

            # Delete the file
            deleted = manager.delete_file(file_path)
            assert deleted is True
            assert not Path(file_path).exists()
        finally:
            manager.cleanup()

    def test_delete_file_path_traversal_blocked(self):
        """Test that path traversal in delete is blocked."""
        from app.components.file_upload import FileUploadManager

        manager = FileUploadManager()

        try:
            # Attempt to delete outside base path
            result = manager.delete_file("/etc/passwd")
            assert result is False

            result = manager.delete_file("../../../etc/passwd")
            assert result is False
        finally:
            manager.cleanup()

    def test_cleanup(self):
        """Test cleanup removes all files."""
        from app.components.file_upload import FileUploadManager

        temp_dir = Path(tempfile.mkdtemp())
        manager = FileUploadManager(temp_dir)

        # Save some files
        manager.save_file("test.txt", b"content")

        assert temp_dir.exists()

        manager.cleanup()

        assert not temp_dir.exists()


class TestSupportedFileTypes:
    """Tests for supported file types configuration."""

    def test_all_types_have_required_fields(self):
        """Test that all file types have required configuration."""
        from app.components.file_upload import SUPPORTED_FILE_TYPES

        required_fields = ["extensions", "mime_types", "max_size_mb", "description", "icon"]

        for file_type, config in SUPPORTED_FILE_TYPES.items():
            for field in required_fields:
                assert field in config, f"Missing {field} in {file_type}"

    def test_extensions_start_with_dot(self):
        """Test that all extensions start with a dot."""
        from app.components.file_upload import SUPPORTED_FILE_TYPES

        for file_type, config in SUPPORTED_FILE_TYPES.items():
            for ext in config["extensions"]:
                assert ext.startswith("."), f"Extension {ext} in {file_type} should start with ."

    def test_max_sizes_reasonable(self):
        """Test that max sizes are reasonable."""
        from app.components.file_upload import SUPPORTED_FILE_TYPES

        for file_type, config in SUPPORTED_FILE_TYPES.items():
            max_size = config["max_size_mb"]
            assert max_size > 0, f"Max size for {file_type} should be positive"
            assert max_size <= 200, f"Max size for {file_type} seems too large"


# Pytest fixtures
@pytest.fixture
def upload_manager():
    """Create a FileUploadManager and cleanup after test."""
    from app.components.file_upload import FileUploadManager

    manager = FileUploadManager()
    yield manager
    manager.cleanup()


@pytest.fixture
def temp_dir():
    """Create a temporary directory for tests."""
    temp = Path(tempfile.mkdtemp())
    yield temp
    shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
