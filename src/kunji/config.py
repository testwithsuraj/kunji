"""User configuration (TOML). Never stores API keys — those live in the OS keychain."""

from __future__ import annotations

import copy
import json
import math
import os
import sys
import tempfile
import tomllib
from pathlib import Path
from typing import Any

import tomli_w
from platformdirs import user_cache_path, user_config_path, user_data_path

from kunji.constants import APP_NAME
from kunji.i18n import t
from kunji.network import validate_proxy

DEFAULTS: dict[str, Any] = {
    "default_model": "",
    "fallback": [],
    "chat": {
        "system_prompt": "",
        "max_tokens": 4096,
        "history": True,
        "keep_days": 0,
        "reasoning": "off",
        "save_thinking": False,
        "project_file": True,
        "encrypt": False,
    },
    "display": {
        "currency": "USD",
        "usd_rate": 1.0,
        "max_width": 100,
        "theme": "dark",
        "language": "en",
        "motion": True,
        "plain": False,
    },
    "do": {"shell": "", "share_cwd": True},
    "budget": {"daily": {}},
    "keys": {"backend": "keychain"},
    "updates": {"check": True},
    "security": {"secret_scan": True},
    "network": {"catalog": True, "max_retry_wait": 10, "timeout": 180, "connect_timeout": 10},
    "cloud": {"url": "", "checkin": True},
    "providers": {},
    "custom_providers": {},
    "plugins": {"enabled": True, "allow": []},
    "pricing": {},
    "context_limits": {},
    "aliases": {},
}


def _home_override() -> Path | None:
    value = os.environ.get("KUNJI_HOME")
    return Path(value) if value else None


def config_dir() -> Path:
    home = _home_override()
    return home / "config" if home else user_config_path(APP_NAME, appauthor=False)


def data_dir() -> Path:
    home = _home_override()
    return home / "data" if home else user_data_path(APP_NAME, appauthor=False)


def cache_dir() -> Path:
    home = _home_override()
    return home / "cache" if home else user_cache_path(APP_NAME, appauthor=False)


def config_path() -> Path:
    return config_dir() / "config.toml"


def ensure_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        try:
            path.chmod(0o700)
        except OSError:
            pass
    return path


def atomic_write(path: Path, data: bytes, *, create_dir: bool = True) -> None:
    """Write a file atomically so a crash never leaves a half-written config.

    With create_dir=False the folder must already exist and its permissions are left alone
    (kunji's own folders are created private; a folder the user picked is not ours to change).
    """
    if create_dir:
        ensure_dir(path.parent)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-", suffix=path.suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def coerce(value: str) -> Any:
    """Turn a CLI string into bool/int/float/list where that is clearly intended."""
    lowered = value.strip().lower()
    if lowered in {"true", "on", "yes"}:
        return True
    if lowered in {"false", "off", "no"}:
        return False
    try:
        return int(value)
    except ValueError:
        pass
    try:
        return float(value)
    except ValueError:
        pass
    if value.strip().startswith("["):
        try:
            parsed = json.loads(value)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass
    return value


_proxy_warned: list[bool] = []  # one warning per process about an unusable network.proxy


class ConfigError(Exception):
    pass


TIMEOUT_KEYS = {"network.timeout": 180.0, "network.connect_timeout": 10.0}


MAX_TIMEOUT_SECONDS = 86400.0  # one day; larger values are rejected by the socket layer anyway


def _positive_seconds(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        seconds = float(value)
    except (OverflowError, ValueError, TypeError):  # e.g. an int too large for a float
        return None
    return seconds if math.isfinite(seconds) and 0 < seconds <= MAX_TIMEOUT_SECONDS else None


def _keep_days(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def validate_setting(key: str, value: Any) -> None:
    """Raise ConfigError if `value` is not acceptable for `key` (only checked for some keys)."""
    if key == "chat.keep_days" and _keep_days(value) is None:
        raise ConfigError(
            f"chat.keep_days must be a whole number of days, 0 or more (got {value!r}). "
            "Use 0 to turn automatic pruning off."
        )
    if key == "chat.reasoning" and value not in ("off", "low", "medium", "high"):
        raise ConfigError(
            f'chat.reasoning must be "off", "low", "medium" or "high" (got {value!r}).'
        )
    if key == "chat.save_thinking" and not isinstance(value, bool):
        raise ConfigError(f"chat.save_thinking must be true or false (got {value!r}).")
    if key == "chat.encrypt" and not isinstance(value, bool):
        raise ConfigError(f"chat.encrypt must be true or false (got {value!r}).")
    if key == "display.motion" and not isinstance(value, bool):
        raise ConfigError(f"display.motion must be true or false (got {value!r}).")
    if key == "plugins.enabled" and not isinstance(value, bool):
        raise ConfigError(f"plugins.enabled must be true or false (got {value!r}).")
    if key == "plugins.allow" and not (
        isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)
    ):
        raise ConfigError(
            f"plugins.allow must be a list of plugin names (got {value!r}), "
            """e.g. kunji config set plugins.allow '["bedrock"]'."""
        )
    if key == "security.secret_scan" and not isinstance(value, bool):
        raise ConfigError(f"security.secret_scan must be true or false (got {value!r}).")
    if key == "display.plain" and not isinstance(value, bool):
        raise ConfigError(f"display.plain must be true or false (got {value!r}).")
    if key in TIMEOUT_KEYS and _positive_seconds(value) is None:
        raise ConfigError(
            f"{key} must be a positive number of seconds, at most {MAX_TIMEOUT_SECONDS:g} "
            f"(got {value!r})."
        )
    if key == "display.theme" and value not in ("dark", "light", "auto"):
        raise ConfigError(f'display.theme must be "dark", "light" or "auto" (got {value!r}).')
    if key == "keys.backend" and value not in ("keychain", "file"):
        raise ConfigError(t("keys.backend.invalid", value=repr(value)))
    if key == "display.language" and (not isinstance(value, str) or value not in ("en", "hi")):
        raise ConfigError(f'display.language must be "en" or "hi" (got {value!r}).')
    if key == "network.proxy" and value != "":
        try:
            validate_proxy(value)
        except ValueError as exc:
            raise ConfigError(str(exc)) from exc
    if key.startswith("aliases."):
        from kunji.providers.registry import valid_alias_name, valid_alias_target

        name = key[len("aliases.") :]
        if not valid_alias_name(name):
            raise ConfigError(
                f"Alias name '{name}' is not valid. Use lowercase letters, digits, '-' or '_' "
                "(up to 32 characters, no dots or colons), e.g. aliases.fast."
            )
        if not valid_alias_target(value):
            raise ConfigError(
                f"{key} must be a provider:model (got {value!r}), "
                "e.g. groq:llama-3.3-70b-versatile. An alias cannot point to another alias."
            )
    if key.startswith("pricing."):
        ref, _, field = key[len("pricing.") :].rpartition(".")
        if not ref.strip('"') or field not in PRICE_FIELDS:
            raise ConfigError(
                f"{key} must end in a price field: {', '.join(sorted(PRICE_FIELDS))} "
                "(e.g. pricing.openai:gpt-4.1.input)."
            )


PRICE_FIELDS = {"input", "output", "cache_read", "cache_write"}


def _split_key(dotted: str) -> list[str]:
    """Split a dotted key, keeping `provider:model` refs (which may contain dots) whole.

    `context_limits.openai:gpt-4.1` is the table plus one key; `pricing.openai:gpt-4.1.input`
    is the table, the ref and a price field.
    """
    table, _, rest = dotted.partition(".")
    if not rest or table not in {"context_limits", "pricing"}:
        return dotted.split(".")
    if table == "pricing":
        ref, _, field = rest.rpartition(".")
        if field in PRICE_FIELDS and ref:
            return [table, ref.strip('"'), field]
    return [table, rest.strip('"')]


class Config:
    def __init__(self, data: dict[str, Any], path: Path):
        self.data = data
        self.path = path

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        path = path or config_path()
        user: dict[str, Any] = {}
        if path.exists():
            try:
                user = tomllib.loads(path.read_text(encoding="utf-8"))
            except tomllib.TOMLDecodeError as exc:
                raise ConfigError(f"Config file is not valid TOML: {path}\n{exc}") from exc
        return cls(_deep_merge(DEFAULTS, user), path)

    def save(self) -> None:
        atomic_write(self.path, tomli_w.dumps(self.data).encode("utf-8"))

    def get(self, dotted: str, default: Any = None) -> Any:
        node: Any = self.data
        for part in _split_key(dotted):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node

    def set(self, dotted: str, value: Any) -> None:
        parts = _split_key(dotted)
        node = self.data
        for part in parts[:-1]:
            child = node.get(part)
            if not isinstance(child, dict):
                child = {}
                node[part] = child
            node = child
        node[parts[-1]] = value

    def unset(self, dotted: str) -> bool:
        parts = _split_key(dotted)
        node = self.data
        for part in parts[:-1]:
            node = node.get(part)
            if not isinstance(node, dict):
                return False
        return node.pop(parts[-1], None) is not None

    # Convenience accessors ---------------------------------------------------
    @property
    def max_width(self) -> int:
        try:
            return max(40, int(self.get("display.max_width", 100)))
        except (TypeError, ValueError):
            return 100

    @property
    def motion(self) -> bool:
        """False when display.motion is off; anything but a real boolean means on."""
        return self.get("display.motion", True) is not False

    @property
    def keep_days(self) -> int:
        """Days to keep saved chats; 0 (also for an invalid value) means keep forever."""
        return _keep_days(self.get("chat.keep_days")) or 0

    def timeout_seconds(self, key: str) -> float:
        """A network timeout in seconds; an invalid value in config.toml means the default."""
        parsed = _positive_seconds(self.get(key))
        return parsed if parsed is not None else TIMEOUT_KEYS[key]

    @property
    def proxy(self) -> str | None:
        """network.proxy; None if unset, empty or invalid (then a warning says it is ignored)."""
        return self.usable_proxy(warn=True)

    def usable_proxy(self, warn: bool = False) -> str | None:
        """Like `proxy`; `warn` prints one stderr warning per process if the setting is unusable."""
        value = self._proxy_value()
        if value is None:
            return None
        if problem := self.proxy_problem():
            if warn and not _proxy_warned:
                _proxy_warned.append(True)
                print(
                    f"kunji: network.proxy is ignored, so requests do not use it. {problem} "
                    "Fix it with: kunji config set network.proxy http://host:port "
                    "(or remove it with: kunji config unset network.proxy)",
                    file=sys.stderr,
                )
            return None
        return value.strip()

    def _proxy_value(self) -> str | None:
        value = self.get("network.proxy")
        return None if value is None or value == "" else value

    def proxy_problem(self) -> str | None:
        """Why network.proxy in config.toml cannot be used (it is then ignored), or None."""
        value = self._proxy_value()
        if value is None:
            return None
        try:
            validate_proxy(value)
        except ValueError as exc:
            return str(exc)
        return None

    def provider_entry(self, provider_id: str) -> dict[str, Any]:
        entry = self.data.setdefault("providers", {}).get(provider_id)
        return entry if isinstance(entry, dict) else {}
