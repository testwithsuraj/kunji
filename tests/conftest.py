import os

# Tests must never reach the real OS keychain (macOS Keychain, Windows Credential Manager, Secret
# Service). Selecting the "fail" backend before keyring is imported means that even code that runs
# outside the per-test in-memory keyring below (collection, import time) cannot read or write it.
os.environ.setdefault("PYTHON_KEYRING_BACKEND", "keyring.backends.fail.Keyring")

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError
from rich.console import Console

from kunji import keystore
from kunji.providers import BUILTIN
from kunji.ui import set_console
from kunji.ui.theme import THEME


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.store: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.store.get((service, username))

    def set_password(self, service, username, password):
        self.store[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.store:
            raise PasswordDeleteError("missing")
        del self.store[(service, username)]


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets its own config/data/cache dirs and an in-memory keychain."""
    monkeypatch.setenv("KUNJI_HOME", str(tmp_path / "home"))
    for var in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "KUNJI_DEV",
        "KUNJI_DEV_PUBLIC_KEY",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
    ):
        monkeypatch.delenv(var, raising=False)
    for spec in BUILTIN.values():
        for var in keystore.env_names(spec.id, spec.env_vars):
            monkeypatch.delenv(var, raising=False)
    # Never download real price lists. `kunji chat` and `kunji compare` refresh them in a
    # background thread that can outlive its test; if it finishes during a later test it writes
    # real prices over that test's fake cache (this made test_price_lookup_order flaky on CI).
    from kunji import catalog

    def _no_network(url, timeout=6.0, proxy=None):
        raise OSError(f"network disabled in tests: {url}")

    monkeypatch.setattr(catalog, "_real_fetch_json", catalog._fetch_json, raising=False)
    monkeypatch.setattr(catalog, "_fetch_json", _no_network)
    # Whatever provider plugins are installed in the developer's environment must not leak into
    # tests: no entry points unless a test patches them in (see tests/test_plugins.py).
    from kunji.providers import plugins

    monkeypatch.setattr(plugins, "entry_points", lambda group=None: [])
    plugins.reset_cache()
    backend = MemoryKeyring()
    previous = keyring.get_keyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)
    plugins.reset_cache()


@pytest.fixture
def console_at():
    from kunji.ui import theme

    saved = (theme._console, theme._err_console)

    def make(width: int) -> Console:
        console = Console(
            theme=THEME,
            width=width,
            record=True,
            force_terminal=True,
            color_system="truecolor",
            height=40,
        )
        set_console(console)
        return console

    yield make
    theme._console, theme._err_console = saved


@pytest.fixture
def real_fetch_json(isolated):
    """The real catalog._fetch_json (the autouse fixture stubs it so nothing hits the network)."""
    from kunji import catalog

    return catalog._real_fetch_json


@pytest.fixture(autouse=True)
def _reset_theme():
    from kunji.ui.theme import apply_theme

    apply_theme("dark")
    yield
    apply_theme("dark")


@pytest.fixture(autouse=True)
def _reset_language():
    from kunji.i18n import set_language

    set_language("en")
    yield
    set_language("en")
