"""Smoke tests for package imports and metadata."""

from __future__ import annotations

import importlib.metadata
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

import starling
import starling.billing
import starling.capture
import starling.config
import starling.reader

if TYPE_CHECKING:
    from pathlib import Path


def test_package_imports() -> None:
    """Test that starling package imports and exposes __version__ as a non-empty str."""
    assert isinstance(starling.__version__, str)
    assert len(starling.__version__) > 0


def test_getattr_unknown_attribute_raises_attribute_error() -> None:
    """Test that starling.__getattr__ only special-cases __version__, per PEP 562."""
    assert not hasattr(starling, "nope")
    with pytest.raises(AttributeError):
        _ = starling.nope


def test_getattr_version_resolved_lazily_and_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that __version__ is resolved via importlib.metadata once, then cached."""
    monkeypatch.delattr(starling, "__version__", raising=False)
    calls: list[str] = []

    def fake_version(name: str) -> str:
        calls.append(name)
        return "9.9.9-test"

    monkeypatch.setattr("importlib.metadata.version", fake_version)

    assert starling.__version__ == "9.9.9-test"
    assert starling.__version__ == "9.9.9-test"
    assert calls == ["starling"]


def test_version_matches_installed_metadata() -> None:
    """Test that package version matches installed metadata."""
    try:
        installed_version = importlib.metadata.version("starling")
    except importlib.metadata.PackageNotFoundError:
        pytest.skip("starling not installed; bare source checkout")
    assert installed_version == starling.__version__


def test_reader_module_imports_without_side_effects() -> None:
    """Test that reader module imports cleanly without side effects."""
    import starling.reader  # noqa: F401 - imported for side-effect verification


def test_reader_exposes_pure_helpers() -> None:
    """Test that reader exposes all expected pure helper functions."""
    reader = starling.reader
    helpers = [
        "wav_pcm_frames",
        "combine_audio_chunks",
        "get_monthly_total",
        "initialize_usage_logger",
        "log_usage",
        "spinner",
    ]
    for helper_name in helpers:
        assert hasattr(reader, helper_name), f"Missing helper: {helper_name}"
        helper = getattr(reader, helper_name)
        assert callable(helper), f"Not callable: {helper_name}"


def test_reader_exposes_pipeline_functions() -> None:
    """Test that reader exposes every function introduced by the Phase 3a pipeline extraction."""
    reader = starling.reader
    functions = [
        "run_read",
        "run_usage",
        "process_file",
        "synthesize_text",
        "resolve_voice_pool",
        "archive_file",
        "confirm_overwrite",
        "spinner_running",
    ]
    for name in functions:
        assert hasattr(reader, name), f"Missing function: {name}"
        assert callable(getattr(reader, name)), f"Not callable: {name}"


def test_billing_exposes_counting_helpers() -> None:
    """Test that billing exposes the Google-free helpers `read` and capture both count with."""
    functions = [
        "remove_citations",
        "convert_numbers_to_words",
        "prepare_text",
        "split_text_into_chunks",
        "get_monthly_total",
        "format_monthly_total",
        "plan_dry_run",
    ]
    for name in functions:
        assert callable(getattr(starling.billing, name, None)), f"Missing function: {name}"


def test_reader_log_paths_come_from_config() -> None:
    """Test that reader's log paths are absolute and match a freshly loaded config."""
    reader = starling.reader
    config = starling.config.load_config()

    assert config.usage_log_path == reader.USAGE_LOG_PATH
    assert config.error_log_path == reader.ERROR_LOG_PATH
    assert reader.USAGE_LOG_PATH.is_absolute()
    assert reader.ERROR_LOG_PATH.is_absolute()


def test_capture_module_imports_without_side_effects() -> None:
    """Test that importing starling.capture returns promptly: no window, no mainloop."""
    result = subprocess.run(
        [sys.executable, "-c", "import starling.capture"],
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode()


def test_capture_module_imports_without_tkinter() -> None:
    """Importing capture must not require tkinter -- CI's ubuntu-latest runner lacks it."""
    script = (
        "import builtins, sys\n"
        "real_import = builtins.__import__\n"
        "def blocked(name, *a, **k):\n"
        "    if name == 'tkinter' or name.startswith('tkinter.'):\n"
        "        raise ModuleNotFoundError(name)\n"
        "    return real_import(name, *a, **k)\n"
        "builtins.__import__ = blocked\n"
        "import starling.capture\n"
        "assert starling.capture.tk is None\n"
        "assert starling.capture.run_capture() == 1\n"
    )
    # S603: script is a fixed literal built above, not user input.
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", script],
        capture_output=True,
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode()


def test_capture_exposes_public_surface() -> None:
    """Test that capture exposes the Tk front end: CaptureWindow and run_capture."""
    capture = starling.capture
    for name in ["CaptureWindow", "run_capture"]:
        assert hasattr(capture, name), f"Missing symbol: {name}"
        assert callable(getattr(capture, name)), f"Not callable: {name}"


def test_capture_session_exposes_public_surface() -> None:
    """Test that capture_session exposes the session, the summary and the pure helpers."""
    import starling.capture_session as session

    names = [
        "CaptureSession",
        "summarize_queue",
        "make_filename_ready",
        "refine_text",
        "shorten_text",
        "describe_status",
        "choose_capture_mode",
        "title_text",
    ]
    for name in names:
        assert hasattr(session, name), f"Missing symbol: {name}"
        assert callable(getattr(session, name)), f"Not callable: {name}"


def test_capture_terminal_exposes_public_surface() -> None:
    """Test that capture_terminal exposes its entry point, class and stdin pump."""
    import starling.capture_terminal as terminal

    for name in ["run_terminal_capture", "TerminalCapture", "pump_lines"]:
        assert hasattr(terminal, name), f"Missing symbol: {name}"
        assert callable(getattr(terminal, name)), f"Not callable: {name}"


def test_dropped_dependencies_are_not_imported(package_dir: Path) -> None:
    """Test that pandas is not imported (only comments allowed)."""
    reader_path = package_dir / "reader.py"
    capture_path = package_dir / "capture.py"
    session_path = package_dir / "capture_session.py"

    for module_file in [reader_path, capture_path, session_path]:
        source = module_file.read_text(encoding="utf-8")
        for line in source.splitlines():
            stripped = line.strip()
            # Skip comment lines
            if stripped.startswith("#"):
                continue
            # Check for live imports
            assert "import pandas" not in stripped, (
                f"Found live pandas import in {module_file.name}"
            )
