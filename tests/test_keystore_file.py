import os
import stat

import keyring
import pytest
from typer.testing import CliRunner

from kunji import keystore
from kunji.cli import app
from kunji.config import Config
from kunji.constants import KEYRING_SERVICE

runner = CliRunner()
PASS = "correct horse battery staple"


@pytest.fixture(autouse=True)
def file_backend(monkeypatch):
    monkeypatch.setattr(keystore, "_LOG2_N", 10)  # fast scrypt for tests
    monkeypatch.setenv(keystore.PASSPHRASE_ENV, PASS)
    keystore.forget_passphrase()
    cfg = Config.load()
    cfg.set("keys.backend", "file")
    cfg.save()
    yield
    keystore.forget_passphrase()


def test_roundtrip_is_encrypted_and_private():
    keystore.set_key("openai", "sk-secret-value-123")
    path = keystore.keys_file()
    assert b"sk-secret-value-123" not in path.read_bytes()
    assert keystore.get_key("openai") == ("sk-secret-value-123", "file")
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    keystore.forget_passphrase()
    assert keystore.get_key("openai")[0] == "sk-secret-value-123"


def test_nothing_goes_to_the_keychain(isolated):
    keystore.set_key("openai", "sk-abc")
    assert isolated.store == {}


def test_wrong_passphrase_errors_and_does_not_change_file(monkeypatch):
    keystore.set_key("openai", "sk-abc")
    before = keystore.keys_file().read_bytes()
    keystore.forget_passphrase()
    monkeypatch.setenv(keystore.PASSPHRASE_ENV, "wrong")
    with pytest.raises(keystore.KeyStoreError, match="Wrong passphrase"):
        keystore.get_key("openai")
    with pytest.raises(keystore.KeyStoreError, match="Wrong passphrase"):
        keystore.set_key("groq", "gsk-1")
    assert keystore.keys_file().read_bytes() == before
    monkeypatch.setenv(keystore.PASSPHRASE_ENV, PASS)
    assert keystore.get_key("openai")[0] == "sk-abc"


def test_tampered_file_is_rejected():
    keystore.set_key("openai", "sk-abc")
    path = keystore.keys_file()
    blob = bytearray(path.read_bytes())
    blob[-1] ^= 1
    path.write_bytes(bytes(blob))
    keystore.forget_passphrase()
    with pytest.raises(keystore.KeyStoreError):
        keystore.get_key("openai")


def test_garbage_file_is_not_overwritten():
    keystore.keys_file().parent.mkdir(parents=True, exist_ok=True)
    keystore.keys_file().write_bytes(b"not a keys file at all, just text" * 4)
    with pytest.raises(keystore.KeyStoreError):
        keystore.set_key("openai", "sk-abc")
    assert keystore.keys_file().read_bytes().startswith(b"not a keys file")


def test_delete_key():
    keystore.set_key("openai", "sk-abc")
    keystore.set_key("groq", "gsk-1")
    assert keystore.delete_key("openai") is True
    assert keystore.delete_key("openai") is False
    assert keystore.get_key("groq")[0] == "gsk-1"


def test_no_passphrase_without_terminal_is_a_clear_error(monkeypatch):
    monkeypatch.delenv(keystore.PASSPHRASE_ENV)
    with pytest.raises(keystore.KeyStoreError, match="passphrase"):
        keystore.set_key("openai", "sk-abc")
    assert not keystore.keys_file().exists()


def test_env_key_still_wins():
    keystore.set_key("openai", "sk-file")
    os.environ["OPENAI_API_KEY"] = "sk-env"
    try:
        assert keystore.get_key("openai", ("OPENAI_API_KEY",)) == ("sk-env", "env:OPENAI_API_KEY")
    finally:
        del os.environ["OPENAI_API_KEY"]


def test_backend_setting_is_validated():
    result = runner.invoke(app, ["config", "set", "keys.backend", "cloud"])
    assert result.exit_code != 0
    assert Config.load().get("keys.backend") == "file"


def test_migrate_to_keychain_and_back(isolated):
    keystore.set_key("openai", "sk-abc")
    result = runner.invoke(app, ["keys", "migrate", "--to", "keychain"])
    assert result.exit_code == 0, result.output
    assert isolated.store[(KEYRING_SERVICE, "openai")] == "sk-abc"
    assert not keystore.keys_file().exists()
    assert Config.load().get("keys.backend") == "keychain"

    result = runner.invoke(app, ["keys", "migrate", "--to", "file"])
    assert result.exit_code == 0, result.output
    assert isolated.store == {}
    assert keystore.get_key("openai") == ("sk-abc", "file")
    assert Config.load().get("keys.backend") == "file"


def test_migrate_to_file_from_keychain(isolated):
    cfg = Config.load()
    cfg.set("keys.backend", "keychain")
    cfg.save()
    keyring.set_password(KEYRING_SERVICE, "groq", "gsk-1")
    result = runner.invoke(app, ["keys", "migrate", "--to", "file"])
    assert result.exit_code == 0, result.output
    assert (KEYRING_SERVICE, "groq") not in isolated.store
    assert keystore.get_key("groq") == ("gsk-1", "file")


def test_migrate_wrong_passphrase_keeps_everything(isolated, monkeypatch):
    keystore.set_key("openai", "sk-abc")
    keystore.forget_passphrase()
    monkeypatch.setenv(keystore.PASSPHRASE_ENV, "wrong")
    before = keystore.keys_file().read_bytes()
    result = runner.invoke(app, ["keys", "migrate", "--to", "keychain"])
    assert result.exit_code != 0
    assert keystore.keys_file().read_bytes() == before
    assert isolated.store == {}
    assert Config.load().get("keys.backend") == "file"


def test_migrate_rejects_unknown_target():
    result = runner.invoke(app, ["keys", "migrate", "--to", "cloud"])
    assert result.exit_code == 1


def test_doctor_recommends_file_without_keychain(monkeypatch):
    cfg = Config.load()
    cfg.set("keys.backend", "keychain")
    cfg.save()
    keyring.set_keyring(keyring.backends.fail.Keyring())
    result = runner.invoke(app, ["doctor"])
    assert "keys migrate --to file" in " ".join(result.output.split())


class _FlakyKeyring:
    """Wraps the in-memory keyring and fails selected operations."""

    def __init__(self, inner, fail_get=(), fail_delete=()):
        self.inner, self.fail_get, self.fail_delete = inner, set(fail_get), set(fail_delete)

    def get_password(self, service, name):
        if name in self.fail_get:
            raise keyring.errors.KeyringError("locked")
        return self.inner.get_password(service, name)

    def set_password(self, service, name, value):
        self.inner.set_password(service, name, value)

    def delete_password(self, service, name):
        if name in self.fail_delete:
            raise keyring.errors.KeyringError("locked")
        self.inner.delete_password(service, name)


def _use_keychain():
    cfg = Config.load()
    cfg.set("keys.backend", "keychain")
    cfg.save()


def test_migrate_aborts_when_a_keychain_key_cannot_be_read(isolated, monkeypatch):
    _use_keychain()
    keyring.set_password(KEYRING_SERVICE, "groq", "gsk-1")
    flaky = _FlakyKeyring(isolated, fail_get={"groq"})
    monkeypatch.setattr(keystore, "keyring", flaky)
    monkeypatch.setattr(keystore, "_keychain_available", lambda: True)
    with pytest.raises(keystore.KeyStoreError):
        keystore.migrate(["groq"], "file")
    assert not keystore.keys_file().exists()
    assert isolated.store[(KEYRING_SERVICE, "groq")] == "gsk-1"


def test_migrate_reports_old_copies_it_could_not_remove(isolated, monkeypatch):
    _use_keychain()
    keyring.set_password(KEYRING_SERVICE, "groq", "gsk-1")
    flaky = _FlakyKeyring(isolated, fail_delete={"groq"})
    monkeypatch.setattr(keystore, "keyring", flaky)
    monkeypatch.setattr(keystore, "_keychain_available", lambda: True)
    result = runner.invoke(app, ["keys", "migrate", "--to", "file"])
    assert result.exit_code == 0, result.output
    out = " ".join(result.output.split())
    assert "old copies were removed" not in out
    assert "groq" in out
    assert Config.load().get("keys.backend") == "file"


def test_migrate_keeps_old_copies_if_config_cannot_be_saved(isolated, monkeypatch):
    _use_keychain()
    keyring.set_password(KEYRING_SERVICE, "groq", "gsk-1")

    def boom(self):
        raise OSError("read-only")

    monkeypatch.setattr(Config, "save", boom)
    result = runner.invoke(app, ["keys", "migrate", "--to", "file"])
    assert result.exit_code != 0
    assert isolated.store[(KEYRING_SERVICE, "groq")] == "gsk-1"


def test_compare_unlocks_the_store_once_before_the_workers(monkeypatch):
    calls = []
    monkeypatch.setattr(keystore, "unlock", lambda: calls.append("unlock"))
    monkeypatch.setattr(
        "kunji.compare.collect_lanes", lambda *a, **k: calls.append("collect") or []
    )
    runner.invoke(app, ["compare", "--json", "-m", "openai:a", "-m", "groq:b", "hi"])
    assert calls[:1] == ["unlock"]
