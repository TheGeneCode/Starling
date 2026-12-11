"""Tests for where Starling finds its ``.env`` settings file (`starling.config.load_env_file`)."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Final

import pytest

from starling import config

if TYPE_CHECKING:
    from pathlib import Path

SENTINEL: Final = "STARLING_SETTINGS_TEST_SENTINEL"
# Captured at import, before conftest's autouse `no_settings_file` replaces it per test.
REAL_LOAD_SETTINGS: Final = config.load_settings


@pytest.fixture
def sentinel(monkeypatch: pytest.MonkeyPatch) -> str:
    """
    Make SENTINEL absent now and absent again after the test.

    load_dotenv writes os.environ directly, which monkeypatch does not track; setting then
    deleting through monkeypatch records "absent" as the value to restore.
    """
    monkeypatch.setenv(SENTINEL, "")
    monkeypatch.delenv(SENTINEL)
    return SENTINEL


@pytest.fixture
def no_xdg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(config.XDG_CONFIG_HOME_VAR, raising=False)


@pytest.fixture
def installed_package(fake_home: Path) -> Path:
    """Return a package directory laid out like a uv tool install under the fake home."""
    package = fake_home / ".local" / "share" / "uv" / "tools" / "starling" / "site-packages"
    package = package / "starling"
    package.mkdir(parents=True)
    return package


@pytest.fixture
def checkout_package(tmp_path: Path) -> Path:
    """Return a package directory laid out like this repository's src layout."""
    root = tmp_path / "checkout"
    package = root / "src" / "starling"
    package.mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\nname = 'starling'\n", encoding="utf-8")
    return package


@pytest.fixture
def user_file(fake_home: Path) -> Path:
    return fake_home / ".config" / "starling" / ".env"


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


@pytest.fixture
def notices() -> list[str]:
    return []


# --------------------------------------------------------------------------- settings_file


def test_settings_file_defaults_under_dot_config(fake_home: Path, no_xdg: None) -> None:
    assert config.settings_file() == fake_home / ".config" / "starling" / ".env"


def test_settings_file_honours_absolute_xdg_config_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(config.XDG_CONFIG_HOME_VAR, str(tmp_path / "xdg"))
    assert config.settings_file() == tmp_path / "xdg" / "starling" / ".env"


@pytest.mark.parametrize("value", ["relative/dir", "   "])
def test_settings_file_ignores_relative_or_blank_xdg_config_home(
    fake_home: Path, monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv(config.XDG_CONFIG_HOME_VAR, value)
    assert config.settings_file() == fake_home / ".config" / "starling" / ".env"


# --------------------------------------------------------------------------- checkout


def test_checkout_env_file_is_the_repo_root_env(checkout_package: Path) -> None:
    assert config.checkout_env_file(checkout_package) == checkout_package.parents[1] / ".env"


def test_installed_package_is_not_a_checkout(installed_package: Path) -> None:
    assert config.checkout_env_file(installed_package) is None


def test_src_dir_without_pyproject_is_not_a_checkout(tmp_path: Path) -> None:
    package = tmp_path / "src" / "starling"
    package.mkdir(parents=True)
    assert config.checkout_env_file(package) is None


# --------------------------------------------------------------------------- load_env_file


def test_user_file_is_loaded(
    installed_package: Path, user_file: Path, sentinel: str, notices: list[str]
) -> None:
    _write(user_file, f"{sentinel}=from-user-file\n")

    loaded = config.load_env_file(
        user_file=user_file, package_dir=installed_package, warn=notices.append
    )

    assert loaded == user_file
    assert os.environ[sentinel] == "from-user-file"
    assert notices == []


def test_real_environment_beats_the_file(
    installed_package: Path, user_file: Path, sentinel: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(user_file, f"{sentinel}=from-file\n")
    monkeypatch.setenv(sentinel, "from-shell")

    config.load_env_file(user_file=user_file, package_dir=installed_package)

    assert os.environ[sentinel] == "from-shell"


def test_checkout_env_wins_over_user_file(
    checkout_package: Path, user_file: Path, sentinel: str
) -> None:
    checkout_env = _write(checkout_package.parents[1] / ".env", f"{sentinel}=checkout\n")
    _write(user_file, f"{sentinel}=user\n")

    loaded = config.load_env_file(user_file=user_file, package_dir=checkout_package)

    assert loaded == checkout_env
    assert os.environ[sentinel] == "checkout"


def test_checkout_without_env_falls_back_to_user_file(
    checkout_package: Path, user_file: Path, sentinel: str
) -> None:
    _write(user_file, f"{sentinel}=user\n")
    assert config.load_env_file(user_file=user_file, package_dir=checkout_package) == user_file


def test_legacy_home_env_is_loaded_with_a_notice(
    installed_package: Path, user_file: Path, fake_home: Path, sentinel: str, notices: list[str]
) -> None:
    legacy = _write(fake_home / ".env", f"{sentinel}=legacy\n")

    loaded = config.load_env_file(
        user_file=user_file, package_dir=installed_package, warn=notices.append
    )

    assert loaded == legacy
    assert os.environ[sentinel] == "legacy"
    assert len(notices) == 1
    # Paths are shown with ~, never the real home directory.
    assert "~/.env" in notices[0]
    assert "~/.config/starling/.env" in notices[0]
    assert str(fake_home) not in notices[0]


def test_legacy_env_with_only_google_credentials_counts(
    installed_package: Path, user_file: Path, fake_home: Path, notices: list[str]
) -> None:
    legacy = _write(fake_home / ".env", f"{config.GOOGLE_CREDENTIALS_VAR}=~/key.json\n")
    # Keep the real environment's value (if any) and restore it afterwards.
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv(config.GOOGLE_CREDENTIALS_VAR, "already-set")
        loaded = config.load_env_file(
            user_file=user_file, package_dir=installed_package, warn=notices.append
        )
    assert loaded == legacy
    assert len(notices) == 1


def test_unrelated_legacy_env_is_left_alone(
    installed_package: Path,
    user_file: Path,
    fake_home: Path,
    notices: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _write(fake_home / ".env", "OTHER_TOOL_SETTINGS_TEST=1\n")
    monkeypatch.delenv("OTHER_TOOL_SETTINGS_TEST", raising=False)

    loaded = config.load_env_file(
        user_file=user_file, package_dir=installed_package, warn=notices.append
    )

    assert loaded is None
    assert "OTHER_TOOL_SETTINGS_TEST" not in os.environ
    assert notices == []


def test_user_file_wins_over_legacy_without_a_notice(
    installed_package: Path, user_file: Path, fake_home: Path, sentinel: str, notices: list[str]
) -> None:
    _write(fake_home / ".env", f"{sentinel}=legacy\n")
    _write(user_file, f"{sentinel}=user\n")

    loaded = config.load_env_file(
        user_file=user_file, package_dir=installed_package, warn=notices.append
    )

    assert loaded == user_file
    assert os.environ[sentinel] == "user"
    assert notices == []


def test_working_directory_env_is_never_read(
    installed_package: Path,
    user_file: Path,
    tmp_path: Path,
    sentinel: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cwd = tmp_path / "articles"
    _write(cwd / ".env", f"{sentinel}=cwd\n")
    monkeypatch.chdir(cwd)

    assert config.load_env_file(user_file=user_file, package_dir=installed_package) is None
    assert sentinel not in os.environ


def test_nothing_found_returns_none(installed_package: Path, user_file: Path) -> None:
    assert config.load_env_file(user_file=user_file, package_dir=installed_package) is None


# --------------------------------------------------------------------------- load_settings


def test_load_settings_runs_once_per_process(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []

    def fake_load_env_file(**kwargs: object) -> None:
        calls.append(kwargs)

    monkeypatch.setattr(config, "load_env_file", fake_load_env_file)
    REAL_LOAD_SETTINGS.cache_clear()
    try:
        REAL_LOAD_SETTINGS()
        REAL_LOAD_SETTINGS()
    finally:
        REAL_LOAD_SETTINGS.cache_clear()

    assert len(calls) == 1


def test_display_path_outside_home_is_unchanged(fake_home: Path, tmp_path: Path) -> None:
    outside = tmp_path / "elsewhere" / ".env"
    assert config.display_path(outside) == str(outside)


def test_user_file_that_is_a_directory_falls_through_to_legacy(
    installed_package: Path, user_file: Path, fake_home: Path, sentinel: str, notices: list[str]
) -> None:
    user_file.mkdir(parents=True)
    legacy = _write(fake_home / ".env", f"{sentinel}=legacy\n")

    loaded = config.load_env_file(
        user_file=user_file, package_dir=installed_package, warn=notices.append
    )

    assert loaded == legacy
    assert len(notices) == 1


@pytest.mark.parametrize(
    "content", ["", "\n\n", "this line has no equals sign\n", "# only a comment\n"]
)
def test_legacy_env_without_starling_keys_is_ignored(
    installed_package: Path, user_file: Path, fake_home: Path, notices: list[str], content: str
) -> None:
    _write(fake_home / ".env", content)

    loaded = config.load_env_file(
        user_file=user_file, package_dir=installed_package, warn=notices.append
    )

    assert loaded is None
    assert notices == []


def test_update_check_enabled_reads_settings_before_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The opt-out lives in the settings file, so load_settings must run before os.getenv."""
    from starling import update_check

    monkeypatch.delenv(update_check.UPDATE_CHECK_VAR, raising=False)

    def fake_load_settings() -> None:
        monkeypatch.setenv(update_check.UPDATE_CHECK_VAR, "false")

    monkeypatch.setattr(update_check, "load_settings", fake_load_settings)

    assert update_check.update_check_enabled() is False


def test_display_path_of_home_itself_is_tilde(fake_home: Path) -> None:
    assert config.display_path(fake_home) == "~"
