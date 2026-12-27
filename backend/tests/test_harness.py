"""Temporary database cleanup must survive a file that Windows has not released yet."""
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "evals"))
import harness  # noqa: E402


def locked_unlink(monkeypatch, times):
    real, calls = Path.unlink, []

    def unlink(path, *args, **kwargs):
        calls.append(path)
        if len(calls) <= times:
            raise PermissionError("file in use")
        real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    return calls


def test_cleanup_waits_for_the_database_to_be_released(tmp_path, monkeypatch):
    folder = tmp_path / "db"
    folder.mkdir()
    (folder / "t.db").write_text("x")
    calls = locked_unlink(monkeypatch, times=3)
    harness.remove_database_dir(folder)
    assert len(calls) == 4 and not folder.exists()


def test_cleanup_never_masks_the_test_result(tmp_path, monkeypatch):
    folder = tmp_path / "db"
    folder.mkdir()
    (folder / "t.db").write_text("x")
    locked_unlink(monkeypatch, times=10**6)
    with pytest.warns(UserWarning, match="Left temporary files"):
        harness.remove_database_dir(folder, timeout=0.3)
