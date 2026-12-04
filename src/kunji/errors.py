"""Turn a ProviderError into an ErrorCard: what happened, why, and the exact next command.

Every place that reports a provider failure goes through `show_provider_error`, so the
wording and layout stay the same in chat, ask, compare and doctor.
"""

from __future__ import annotations

import difflib
import re

from kunji import keystore
from kunji.i18n import t
from kunji.providers import ProviderError, ProviderSpec
from kunji.providers.registry import key_for
from kunji.ui import ErrorCard, get_err_console

_CONTEXT_RE = re.compile(
    r"context[ _-]?(length|window)|too long|too many tokens|maximum.{0,30}tokens|"
    r"exceeds? the (maximum|limit)|reduce the length|input is too large",
    re.IGNORECASE,
)
_CREDITS_RE = re.compile(
    r"insufficient[ _](quota|credits?|funds|balance)|out of credits?|credit balance|billing|"
    r"payment required|add credits",
    re.IGNORECASE,
)
_DNS_RE = re.compile(
    r"name or service not known|nodename nor servname|getaddrinfo|temporary failure in name"
    r"|no address associated|name resolution",
    re.IGNORECASE,
)
_PROXY_RE = re.compile(r"proxy", re.IGNORECASE)


def kind_of(exc: ProviderError) -> str:
    """auth, notfound, credits, rate, context, timeout, dns, proxy, network, server or other."""
    extra_kind = str(exc.extra.get("kind", ""))
    text = f"{exc.message} {exc.extra.get('code', '')}"
    if extra_kind == "timeout":
        return "timeout"
    if extra_kind == "network":
        if _PROXY_RE.search(text):
            return "proxy"
        return "dns" if _DNS_RE.search(text) else "network"
    status = exc.status
    if status == 402 or (status in (429, 400, 403) and _CREDITS_RE.search(text)):
        return "credits"
    if status in (401, 403):
        return "auth"
    if status == 404:
        return "notfound"
    if status == 429:
        return "rate"
    if status in (400, 413, 422) and _CONTEXT_RE.search(text):
        return "context"
    if status is not None and status >= 500:
        return "server"
    return "other"


def _wait_text(seconds: float) -> str:
    return f"{seconds:g} s" if seconds < 120 else f"{seconds / 60:.0f} min"


def _close_matches(provider_id: str, model: str | None) -> list[str]:
    if not model:
        return []
    from kunji.chat import cached_models  # chat imports this module, so import late

    return difflib.get_close_matches(model, cached_models(provider_id), n=3, cutoff=0.5)


def _titles() -> dict[str, str]:
    return {
        "auth": t("errors.auth.title"),
        "notfound": t("errors.notfound.title"),
        "credits": t("errors.credits.title"),
        "rate": t("errors.rate.title"),
        "context": t("errors.context.title"),
        "timeout": t("errors.timeout.title"),
        "dns": t("errors.dns.title"),
        "proxy": t("errors.proxy.title"),
        "network": t("errors.network.title"),
        "server": t("errors.server.title"),
        "other": t("errors.other.title"),
    }


def provider_error_card(
    exc: ProviderError,
    *,
    spec: ProviderSpec | None = None,
    model: str | None = None,
    secret: str | None = None,
    in_chat: bool = False,
    label: str = "",
) -> ErrorCard:
    """The card for `exc`. `spec`/`model` make the suggested commands exact; `label` is a model
    reference shown in the title when several errors share a screen (compare)."""
    kind = kind_of(exc)
    if secret is None and spec is not None:
        try:
            secret = key_for(spec)[0]
        except Exception:  # noqa: BLE001 - redaction is best effort, the keychain may be locked
            secret = None
    name = getattr(spec, "name", None) or str(
        exc.extra.get("provider_name") or t("errors.provider")
    )
    pid = getattr(spec, "id", None) or str(exc.extra.get("provider_id") or "<provider>")
    model = model or (str(exc.extra["model"]) if exc.extra.get("model") else None)
    details = keystore.redact(exc.message, secret)
    reason = ""
    tries: list[str] = []
    if kind == "auth":
        reason = t("errors.auth.reason", name=name)
        tries = [f"kunji keys add {pid}", "kunji doctor"]
    elif kind == "notfound":
        shown = model or t("errors.model")
        reason = t("errors.notfound.reason", name=name, model=shown)
        matches = _close_matches(pid, model) if pid != "<provider>" else []
        if matches:
            reason += " " + t("errors.notfound.close", matches=", ".join(matches))
            tries = [f"/model {pid}:{matches[0]}" if in_chat else f"kunji models {pid}"]
        else:
            tries = ["/models" if in_chat else f"kunji models {pid}"]  # /models takes a name filter
    elif kind == "credits":
        reason = t("errors.credits.reason", name=name)
        tries = [f"kunji keys add {pid}", "kunji doctor"]
    elif kind == "rate":
        if exc.retry_after:
            reason = t("errors.rate.reason_wait", name=name, wait=_wait_text(exc.retry_after))
        else:
            reason = t("errors.rate.reason", name=name)
        # No /retry here: chat drops a refused question, so /retry would resend the one before it.
        tries = ["kunji config set fallback '[\"groq:...\"]'"]
    elif kind == "context":
        reason = t("errors.context.reason", name=name)
        # No /undo here: chat drops the refused question, so /undo would delete the last answer.
        tries = ["/new"] if in_chat else [f"kunji models {pid}"]
    elif kind == "timeout":
        seconds = float(exc.extra.get("seconds") or 0)
        key = str(exc.extra.get("config_key") or "network.timeout")
        reason = t("errors.timeout.reason", name=name, seconds=f"{seconds:g}")
        tries = [f"kunji config set {key} {max(60, int(seconds * 2))}", "kunji doctor"]
    elif kind == "dns":
        reason = t("errors.dns.reason", name=name)
        tries = ["kunji doctor"]
    elif kind == "proxy":
        reason = t("errors.proxy.reason", name=name)
        tries = ["kunji doctor", "kunji config set network.proxy http://host:port"]
    elif kind == "network":
        reason = t("errors.network.reason", name=name)
        tries = (["ollama serve"] if pid == "ollama" else []) + ["kunji doctor"]
    elif kind == "server":
        reason = t("errors.server.reason", name=name)
        tries = ["kunji doctor"]
    else:
        # Not a known failure: show the message as the reason and keep the provider's own hint.
        reason = details
        details = ""
        if exc.hint:
            reason += "\n" + exc.hint
    title = _titles()[kind]
    if label:
        title = f"{label}: {title}"
    return ErrorCard(
        title,
        reason,
        tries,
        details,
        try_label=t("errors.try"),
        details_label=t("errors.details"),
    )


def budget_card(scope_name: str, spent: str, limit: str, scope: str) -> ErrorCard:
    return ErrorCard(
        t("errors.budget.title"),
        t("errors.budget.reason", scope=scope_name, spent=spent, limit=limit),
        [f"kunji budget set {scope} <amount>"],
        try_label=t("errors.try"),
        details_label=t("errors.details"),
    )


def show_provider_error(
    exc: ProviderError,
    *,
    spec: ProviderSpec | None = None,
    model: str | None = None,
    secret: str | None = None,
    in_chat: bool = False,
    label: str = "",
) -> None:
    get_err_console().print(
        provider_error_card(
            exc, spec=spec, model=model, secret=secret, in_chat=in_chat, label=label
        )
    )
