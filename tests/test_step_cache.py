"""Tests for the pipeline step-cache utility.

Validates content-based hashing, manifest persistence, freshness checks,
and correct invalidation when inputs change.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.utils.step_cache import hash_directory, hash_file, is_step_fresh, save_step_manifest

# ───────────────────────────────────────────────────────────────────────
# Fixtures
# ───────────────────────────────────────────────────────────────────────


@pytest.fixture()
def sample_tree(tmp_path: Path) -> Path:
    """Create a small file tree for hashing tests."""
    (tmp_path / "a.txt").write_text("hello\n")
    (tmp_path / "b.csv").write_text("x,y\n1,2\n")
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "c.txt").write_text("nested\n")
    # hidden file should be ignored
    (tmp_path / ".hidden").write_text("secret\n")
    return tmp_path


@pytest.fixture()
def output_dir(tmp_path: Path) -> Path:
    """An empty output directory for manifest tests."""
    d = tmp_path / "output"
    d.mkdir()
    return d


# ───────────────────────────────────────────────────────────────────────
# hash_file
# ───────────────────────────────────────────────────────────────────────


class TestHashFile:
    def test_deterministic(self, tmp_path: Path):
        f = tmp_path / "x.txt"
        f.write_text("deterministic content")
        assert hash_file(f) == hash_file(f)

    def test_different_content(self, tmp_path: Path):
        a = tmp_path / "a.txt"
        b = tmp_path / "b.txt"
        a.write_text("aaa")
        b.write_text("bbb")
        assert hash_file(a) != hash_file(b)

    def test_missing_file_raises(self, tmp_path: Path):
        with pytest.raises(FileNotFoundError):
            hash_file(tmp_path / "nope.txt")


# ───────────────────────────────────────────────────────────────────────
# hash_directory
# ───────────────────────────────────────────────────────────────────────


class TestHashDirectory:
    def test_includes_nested(self, sample_tree: Path):
        hashes = hash_directory(sample_tree)
        assert "a.txt" in hashes
        assert "sub/c.txt" in hashes

    def test_excludes_hidden(self, sample_tree: Path):
        hashes = hash_directory(sample_tree)
        assert ".hidden" not in hashes

    def test_extension_filter(self, sample_tree: Path):
        hashes = hash_directory(sample_tree, extensions=frozenset({".csv"}))
        assert "b.csv" in hashes
        assert "a.txt" not in hashes
        assert "sub/c.txt" not in hashes

    def test_empty_dir(self, tmp_path: Path):
        empty = tmp_path / "empty"
        empty.mkdir()
        assert hash_directory(empty) == {}

    def test_nonexistent_dir(self, tmp_path: Path):
        assert hash_directory(tmp_path / "nope") == {}

    def test_deterministic(self, sample_tree: Path):
        h1 = hash_directory(sample_tree)
        h2 = hash_directory(sample_tree)
        assert h1 == h2


# ───────────────────────────────────────────────────────────────────────
# save_step_manifest / is_step_fresh
# ───────────────────────────────────────────────────────────────────────


class TestManifestRoundTrip:
    def test_save_and_fresh(self, output_dir: Path):
        """After saving a manifest with hashes X, is_step_fresh(X) → True."""
        hashes = {"input/a.xlsx": "aaa111", "input/b.csv": "bbb222"}
        save_step_manifest("test_step", output_dir, hashes)
        assert is_step_fresh("test_step", output_dir, hashes)

    def test_missing_output_dir(self, tmp_path: Path):
        hashes = {"x": "y"}
        assert not is_step_fresh("s", tmp_path / "nonexistent", hashes)

    def test_missing_manifest(self, output_dir: Path):
        hashes = {"x": "y"}
        assert not is_step_fresh("s", output_dir, hashes)

    def test_corrupt_manifest(self, output_dir: Path):
        mpath = output_dir / ".corrupt.manifest.json"
        mpath.write_text("NOT JSON{{{")
        assert not is_step_fresh("corrupt", output_dir, {"a": "b"})

    def test_hash_mismatch_invalidates(self, output_dir: Path):
        """If a file hash changes, the step is stale."""
        original = {"input/a.xlsx": "aaa111"}
        save_step_manifest("step", output_dir, original)
        changed = {"input/a.xlsx": "changed_hash"}
        assert not is_step_fresh("step", output_dir, changed)

    def test_new_file_invalidates(self, output_dir: Path):
        """If a new input file appears, the step is stale."""
        original = {"input/a.xlsx": "aaa111"}
        save_step_manifest("step", output_dir, original)
        with_new = {"input/a.xlsx": "aaa111", "input/c.xlsx": "ccc"}
        assert not is_step_fresh("step", output_dir, with_new)

    def test_removed_file_invalidates(self, output_dir: Path):
        """If an input file was removed, the step is stale."""
        original = {"input/a.xlsx": "aaa111", "input/b.xlsx": "bbb222"}
        save_step_manifest("step", output_dir, original)
        fewer = {"input/a.xlsx": "aaa111"}
        assert not is_step_fresh("step", output_dir, fewer)


class TestArtifactVersionCheck:
    def test_version_match(self, output_dir: Path):
        hashes = {"a": "1"}
        versions = {"chunking_strategy": "1.0.0"}
        save_step_manifest("step", output_dir, hashes, artifact_versions=versions)
        assert is_step_fresh("step", output_dir, hashes, artifact_versions=versions)

    def test_version_mismatch_invalidates(self, output_dir: Path):
        hashes = {"a": "1"}
        save_step_manifest(
            "step", output_dir, hashes, artifact_versions={"chunking_strategy": "1.0.0"}
        )
        assert not is_step_fresh(
            "step", output_dir, hashes, artifact_versions={"chunking_strategy": "2.0.0"}
        )


class TestRequiredOutputs:
    def test_required_output_present(self, output_dir: Path):
        hashes = {"a": "1"}
        save_step_manifest("step", output_dir, hashes)
        # Create the required output file
        (output_dir / "variables.jsonl").write_text("{}")
        assert is_step_fresh("step", output_dir, hashes, required_outputs=["variables.jsonl"])

    def test_required_output_missing(self, output_dir: Path):
        hashes = {"a": "1"}
        save_step_manifest("step", output_dir, hashes)
        assert not is_step_fresh("step", output_dir, hashes, required_outputs=["variables.jsonl"])


class TestManifestContent:
    def test_manifest_is_valid_json(self, output_dir: Path):
        hashes = {"f1": "h1"}
        mpath = save_step_manifest("my_step", output_dir, hashes)
        data = json.loads(mpath.read_text(encoding="utf-8"))
        assert data["step_name"] == "my_step"
        assert data["input_hashes"] == hashes
        assert "completed_at" in data
        assert data["manifest_version"] == "1.0.0"

    def test_extra_metadata_stored(self, output_dir: Path):
        hashes = {"f1": "h1"}
        mpath = save_step_manifest("step", output_dir, hashes, extra_metadata={"record_count": 42})
        data = json.loads(mpath.read_text(encoding="utf-8"))
        assert data["extra"]["record_count"] == 42


# ───────────────────────────────────────────────────────────────────────
# Integration: real file hashing → manifest → freshness
# ───────────────────────────────────────────────────────────────────────


class TestIntegration:
    def test_full_cycle_with_real_files(self, tmp_path: Path):
        """Hash real files, save manifest, verify fresh, modify, verify stale."""
        input_dir = tmp_path / "inputs"
        out_dir = tmp_path / "outputs"
        input_dir.mkdir()
        out_dir.mkdir()

        (input_dir / "data.csv").write_text("a,b\n1,2\n")
        (input_dir / "dict.xlsx").write_bytes(b"\x00\x01\x02")

        hashes = hash_directory(input_dir)
        save_step_manifest("full_test", out_dir, hashes)

        # Fresh: nothing changed
        assert is_step_fresh("full_test", out_dir, hash_directory(input_dir))

        # Modify a file → stale
        (input_dir / "data.csv").write_text("a,b\n1,2\n3,4\n")
        assert not is_step_fresh("full_test", out_dir, hash_directory(input_dir))

    def test_add_file_triggers_rebuild(self, tmp_path: Path):
        """Adding a new input file should invalidate the cache."""
        input_dir = tmp_path / "inputs"
        out_dir = tmp_path / "outputs"
        input_dir.mkdir()
        out_dir.mkdir()

        (input_dir / "a.txt").write_text("hello")
        hashes = hash_directory(input_dir)
        save_step_manifest("add_test", out_dir, hashes)
        assert is_step_fresh("add_test", out_dir, hash_directory(input_dir))

        # Add a new file
        (input_dir / "b.txt").write_text("world")
        assert not is_step_fresh("add_test", out_dir, hash_directory(input_dir))

    def test_delete_file_triggers_rebuild(self, tmp_path: Path):
        """Removing an input file should invalidate the cache."""
        input_dir = tmp_path / "inputs"
        out_dir = tmp_path / "outputs"
        input_dir.mkdir()
        out_dir.mkdir()

        (input_dir / "a.txt").write_text("hello")
        (input_dir / "b.txt").write_text("world")
        hashes = hash_directory(input_dir)
        save_step_manifest("del_test", out_dir, hashes)

        (input_dir / "b.txt").unlink()
        assert not is_step_fresh("del_test", out_dir, hash_directory(input_dir))
