"""Interactive home menu — what you get when you run `kunji` with no command.

Stays open until you choose Exit. Every action is also available as a command
(`kunji keys add`, `kunji compare …`), which is what scripts should use.
"""

from __future__ import annotations

from collections.abc import Callable

import questionary
import typer
from rich.cells import cell_len
from rich.text import Text

from kunji import checkin, history, keystore, project, prompts, upgrade
from kunji import usage as ledger
from kunji.attachments import AttachmentError
from kunji.catalog import fmt_money
from kunji.config import Config, ConfigError
from kunji.history import HistoryError
from kunji.i18n import t
from kunji.keystore import KeyStoreError
from kunji.prompts import PromptError
from kunji.providers import ProviderError
from kunji.providers.registry import all_specs, expand_alias, key_for, parse_ref
from kunji.ui import Capped, Strip, chip, error, get_console, hint, status_text, success
from kunji.ui.fullscreen_form import terminal_size_ok
from kunji.ui.input import interactive, picker_style

BACK = "__back__"
EXIT = "__exit__"


def _ask(question):
    """Run a questionary question; Ctrl+C or Esc returns None instead of raising."""
    try:
        return question.unsafe_ask()
    except KeyboardInterrupt:
        return None


def select(message: str, choices: list, default=None):
    return _ask(
        questionary.select(
            message,
            choices=choices,
            default=default,
            style=picker_style(),
            qmark="◆",
            pointer="❯",
            instruction=t("picker.hint"),
            use_shortcuts=False,
        )
    )


def text(message: str, default: str = "", validate=None, multiline: bool = False):
    return _ask(
        questionary.text(
            message,
            default=default,
            style=picker_style(),
            qmark="◆",
            validate=validate,
            multiline=multiline,
        )
    )


def choice(title: str, value: str, note: str = "") -> questionary.Choice:
    # Pad by display width, not characters: Devanagari vowel signs take no column of their own.
    label = f"{title}{' ' * max(0, 26 - cell_len(title))}{note}" if note else title
    return questionary.Choice(label, value=value)


def form_available() -> bool:
    """True when a full-screen form can run: a real terminal of at least 40x12 that isn't dumb."""
    import os
    import shutil

    if not interactive() or os.environ.get("TERM", "") == "dumb":
        return False
    size = shutil.get_terminal_size((80, 24))
    return terminal_size_ok(size.columns, size.lines)


class Home:
    def __init__(self) -> None:
        self.console = get_console()
        self.cfg = self._load()
        checkin.check_updates_in_background(self.cfg)

    @staticmethod
    def _load() -> Config:
        from kunji.cli import load_config

        return load_config()

    # Helpers ---------------------------------------------------------------------
    def run_safely(self, fn: Callable, *args, **kwargs) -> None:
        """Run a CLI action and always come back to the menu."""
        try:
            fn(*args, **kwargs)
        except typer.Exit:
            pass
        except (ProviderError, KeyStoreError, PromptError, HistoryError) as exc:
            error(getattr(exc, "message", None) or str(exc), getattr(exc, "hint", ""))
        except (AttachmentError, ConfigError, OSError) as exc:
            error(str(exc))
        except KeyboardInterrupt:
            hint("  cancelled")
        self.cfg = self._load()
        self.console.print()

    def configured(self) -> list[str]:
        out = []
        for pid, spec in all_specs(self.cfg).items():
            keyless_custom = spec.custom and not spec.needs_key  # e.g. saved by providers scan
            if (
                self.cfg.provider_entry(pid)
                or keyless_custom
                or (spec.needs_key and key_for(spec)[0])
            ):
                out.append(pid)
        return out

    def header(self) -> None:
        default = str(self.cfg.get("default_model") or "")
        try:
            default_ref = expand_alias(self.cfg, default)
        except ProviderError:
            default_ref = default
        pid, model = parse_ref(default_ref) if default else ("", "")
        self.console.print(Text.assemble(chip("kunji"), (f"  {t('home.tagline')}", "k.dim")))
        # status_text() colours by the English word; the shown word is the translation.
        state = status_text("READY" if default else "SETUP")
        state.plain = t("home.state.ready") if default else t("home.state.setup")
        self.console.print(
            Strip(
                [
                    (t("home.header.default_model"), model or t("home.header.not_set"), 0),
                    (t("home.header.provider"), pid or "—", 2),
                    (t("home.header.providers"), str(len(self.configured())), 3),
                    (t("home.header.today"), fmt_money(self.cfg, ledger.spent_today_usd()), 1),
                    (t("home.header.state"), state, 4),
                ]
            )
        )
        line = upgrade.notice(self.cfg)
        if line:
            self.console.print(Capped(line))

    # Main loop -------------------------------------------------------------------
    def run(self) -> None:
        self.header()
        if not self.configured():
            hint("  " + t("home.welcome"))
            self.console.print()
            self.run_safely(self._scan_local)
            if not self.configured():
                self.run_safely(self._keys_add)
        while True:
            action = select(t("home.menu.question"), self.main_choices())
            self._prune_for(action)
            if action in (None, EXIT):
                self.console.print(Text("  " + t("home.bye"), style="k.dim"))
                return
            handler = getattr(self, f"do_{action}")
            handler()
            if action == "history":
                self._prune_for(None)  # the picker may open any chat, so prune afterwards

    def _prune_for(self, action) -> None:
        """Apply chat.keep_days once we know what the user chose, never pruning a chat they open."""
        from kunji.cli import _auto_prune

        if action == "history":
            return
        last = history.latest() if action == "continue" else None
        _auto_prune(self.cfg, keep=[last.id] if last else [])

    def main_choices(self) -> list:
        has_model = bool(self.cfg.get("default_model"))
        last = history.latest()
        items = []
        if has_model:
            items.append(
                choice(t("home.menu.new_chat"), "chat", str(self.cfg.get("default_model")))
            )
            if last:
                items.append(choice(t("home.menu.continue"), "continue", last.title[:40]))
        items += [
            choice(t("home.menu.history"), "history"),
            choice(
                t("home.menu.prompt"),
                "prompt",
                "@explain, @commit, …",  # i18n: ignore
            ),
            choice(t("home.menu.compare"), "compare"),
            questionary.Separator(" "),
            choice(t("home.menu.model"), "model"),
            choice(t("home.menu.providers"), "providers"),
            choice(t("home.menu.usage"), "usage"),
            choice(t("home.menu.settings"), "settings"),
            choice(t("home.menu.doctor"), "doctor"),
            questionary.Separator(" "),
            choice(t("home.menu.exit"), EXIT),
        ]
        latest = upgrade.available(self.cfg)
        if latest:
            items.insert(
                len(items) - 2,
                choice(
                    t("home.menu.upgrade"), "upgrade", t("home.menu.upgrade_note", version=latest)
                ),
            )
        if not has_model:
            items.insert(
                0,
                choice(
                    t("home.menu.add_provider"), "add_provider", t("home.menu.add_provider_note")
                ),
            )
        return items

    # Actions ---------------------------------------------------------------------
    def _chat(self, record=None) -> None:
        from kunji.chat import ChatSession

        self.console.print()
        system, found = (None, None) if record else project.apply(self.cfg, None)
        ChatSession(self.cfg, system=system, resume=record, from_menu=True, project=found).run()

    def do_chat(self) -> None:
        self.run_safely(self._chat)

    def do_continue(self) -> None:
        self.run_safely(self._chat, history.latest())

    def do_history(self) -> None:
        records = history.list_all()
        if not records:
            hint("  No saved chats yet. Start one from the menu.")
            self.console.print()
            return
        import time

        items = [
            choice(
                r.title[:44],
                r.id,
                f"{r.model.split(':', 1)[-1][:18]:<20}"
                f"{time.strftime('%d %b %H:%M', time.localtime(r.updated))}",
            )
            for r in records[:30]
        ]
        items += [
            questionary.Separator(" "),
            choice("Search chats…", "__search__"),
            choice("Back", BACK),
        ]
        picked = select("Which chat?", items)
        if picked in (None, BACK):
            return
        if picked == "__search__":
            query = text("Search for")
            if query:
                from kunji.cli import history_search

                self.run_safely(history_search, query.split())
            return
        record = history.find(picked)
        action = select(
            record.title[:60],
            [
                choice("Continue this chat", "open"),
                choice("Show it", "show"),
                choice("Export as markdown", "export"),
                choice("Delete", "delete"),
                choice("Back", BACK),
            ],
        )
        from kunji import cli

        if action == "open":
            self.run_safely(self._chat, record)
        elif action == "show":
            self.run_safely(cli.history_show, record.id)
        elif action == "export":
            self.run_safely(cli.history_export, record.id, output=None, fmt="md")
        elif (
            action == "delete"
            and select("Delete this chat?", [choice("No", "no"), choice("Yes, delete it", "yes")])
            == "yes"
        ):
            self.run_safely(cli.history_delete, record.id, False, True)

    def do_prompt(self) -> None:
        items = [
            choice(f"@{p.name}", p.name, p.description) for p in prompts.all_prompts().values()
        ]
        items += [
            questionary.Separator(" "),
            choice("Create a new prompt…", "__new__"),
            choice("Back", BACK),
        ]
        picked = select("Which prompt?", items)
        if picked in (None, BACK):
            return
        from kunji import cli

        if picked == "__new__":
            name = text(
                "Name (lowercase, e.g. standup)",
                validate=lambda v: (
                    bool(prompts.NAME_RE.match(v.strip().lower()))
                    or "Use lowercase letters, numbers and dashes"
                ),
            )
            if not name:
                return
            body = text(
                "Instructions — use {input} where your text goes "
                "(alt+enter or esc then enter to finish)",
                multiline=True,
            )
            if body:
                desc = text("One-line description", default="My prompt") or ""
                self.run_safely(cli.prompts_add, name.strip().lower(), body, desc)
            return
        prompt = prompts.get(picked)
        user_text = ""
        if not prompt.needs_git:
            user_text = text(
                f"Text for @{prompt.name} (alt+enter or esc then enter to finish)", multiline=True
            )
            if user_text is None:
                return
        path = _ask(
            questionary.path(
                "Attach a file? (leave empty to skip)", style=picker_style(), qmark="◆"
            )
        )
        if path is None:
            return
        files = [path.strip()] if path.strip() else None
        self.run_safely(
            cli.run_prompt, prompt.name, [user_text] if user_text else None, None, files, False
        )

    def do_compare(self) -> None:
        from kunji.chat import configured_refs
        from kunji.compare import default_refs

        question = text("Prompt to send to every model")
        if not question:
            return
        defaults = set(default_refs(self.cfg))
        refs = configured_refs(self.cfg)[:40]
        if len(refs) < 2:
            hint("  Add another provider (or fetch models) to compare more than one model.")
        picked = _ask(
            questionary.checkbox(
                "Models to compare (space to tick, enter to start)",
                choices=[questionary.Choice(r, value=r, checked=r in defaults) for r in refs],
                style=picker_style(),
                qmark="◆",
                validate=lambda v: bool(v) or "Tick at least one model",
            )
        )
        if picked:
            from kunji.cli import compare

            self.run_safely(compare, [question], picked)

    def do_model(self) -> None:
        pids = self.configured()
        if not pids:
            hint("  Add a provider first.")
            return self.run_safely(self._keys_add)
        specs = all_specs(self.cfg)
        pid = select(
            "Provider",
            [
                choice(specs[p].name, p, self.cfg.provider_entry(p).get("default_model", ""))
                for p in pids
            ]
            + [choice("Back", BACK)],
        )
        if pid in (None, BACK):
            return
        from kunji.chat import save_models_cache
        from kunji.providers import make_provider
        from kunji.ui import Steps
        from kunji.ui.input import pick_or_type

        found: list[str] = []
        try:
            with Steps() as steps, make_provider(specs[pid], cfg=self.cfg) as provider:
                found = steps.run(
                    f"Fetching models from {specs[pid].name}",
                    provider.list_models,
                    done=lambda m: f"{len(m)} models",
                )
            save_models_cache(pid, found)
        except ProviderError as exc:
            error(exc.message, exc.hint)
        current = self.cfg.provider_entry(pid).get("default_model", "")
        try:
            model = pick_or_type("Model (type to search)", found, default=current)
        except KeyboardInterrupt:
            model = None
        if model:
            from kunji.cli import use

            self.run_safely(use, f"{pid}:{model.strip()}")

    def _scan_local(self) -> None:
        """First-run step: look for local servers, but only if the user says yes."""
        from kunji.cli import providers_scan
        from kunji.ui.input import confirm

        if interactive() and confirm(t("scan.first_run"), default=False):
            providers_scan(yes=False)
            self.console.print()

    def _keys_add(self) -> None:
        from kunji.cli import keys_add

        keys_add(None, None, False, False)

    def do_add_provider(self) -> None:
        self.run_safely(self._keys_add)

    def do_providers(self) -> None:
        from kunji import cli

        action = select(
            "Providers and keys",
            [
                choice("Add or replace a key", "add"),
                choice("List providers", "list"),
                choice("Test my keys", "test"),
                choice("Remove a provider", "remove"),
                choice("Add a custom server", "custom", "LM Studio, vLLM, proxy"),
                choice("Back", BACK),
            ],
        )
        if action == "add":
            self.run_safely(self._keys_add)
        elif action == "list":
            self.run_safely(cli.keys_list, True, as_json=False)
        elif action == "test":
            self.run_safely(cli.keys_test, None)
        elif action == "remove":
            pids = self.configured()
            if not pids:
                hint("  Nothing to remove.")
                return
            pid = select(
                "Remove which provider?", [choice(p, p) for p in pids] + [choice("Back", BACK)]
            )
            if (
                pid not in (None, BACK)
                and select(
                    f"Remove {pid} and its key?", [choice("No", "no"), choice("Yes, remove", "yes")]
                )
                == "yes"
            ):
                self.run_safely(cli.keys_remove, pid, True)
        elif action == "custom":
            pid = text("Short id (e.g. lmstudio)")
            url = pid and text("Base URL", default="http://localhost:1234/v1")
            if pid and url:
                needs_key = (
                    select("Does it need an API key?", [choice("No", "no"), choice("Yes", "yes")])
                    == "yes"
                )
                self.run_safely(
                    cli.providers_add, pid.strip().lower(), url.strip(), None, not needs_key
                )

    def do_usage(self) -> None:
        from kunji import cli

        action = select(
            "Usage and budgets",
            [
                choice("Usage this week", "week"),
                choice("Usage this month", "month"),
                choice("Show budgets", "budgets"),
                choice("Set a daily budget", "set"),
                choice("Remove a budget", "clear"),
                choice("Back", BACK),
            ],
        )
        if action == "week":
            self.run_safely(
                cli.usage_cmd, 7, as_json=False, as_csv=False, by="model", provider=None, model=None
            )
        elif action == "month":
            self.run_safely(
                cli.usage_cmd,
                30,
                as_json=False,
                as_csv=False,
                by="model",
                provider=None,
                model=None,
            )
        elif action == "budgets":
            self.run_safely(cli.budget_show, as_json=False)
        elif action in ("set", "clear"):
            scopes = ["all"] + self.configured()
            scope = select(
                "For which provider?",
                [choice("All providers combined" if s == "all" else s, s) for s in scopes]
                + [choice("Back", BACK)],
            )
            if scope in (None, BACK):
                return
            if action == "clear":
                return self.run_safely(cli.budget_clear, scope)
            currency = str(self.cfg.get("display.currency", "USD"))

            def valid(v: str):
                try:
                    return float(v) > 0 or "Enter an amount above 0"
                except ValueError:
                    return "Enter a number, e.g. 2 or 150"

            amount = text(f"Daily limit in {currency}", validate=valid)
            if amount:
                self.run_safely(cli.budget_set, scope, float(amount))

    def do_settings(self) -> None:
        """Full-screen form when the terminal supports it, else the question-by-question menu."""
        if form_available():
            try:
                done = self._settings_form()
            except Exception as exc:  # e.g. a console that cannot run a full-screen app
                hint(f"  The settings form can't run here ({type(exc).__name__}); using questions.")
            else:
                if done:
                    return
        self._settings_menu()

    def _settings_form(self) -> bool:
        """Show the form and save. Returns False when it could not be shown."""
        from kunji import settings_schema
        from kunji.ui.fullscreen_form import run_form

        edited = run_form(
            settings_schema.form_fields(self.cfg), settings_schema.initial_values(self.cfg)
        )
        if edited is None:
            hint("  Settings unchanged.")
            return True
        try:
            changed = settings_schema.apply(self.cfg, edited)
        except ConfigError as exc:
            error(str(exc))
            return True
        success(f"Saved {len(changed)} setting{'s' if len(changed) != 1 else ''}")
        return True

    def _settings_menu(self) -> None:
        from kunji import cli

        on = lambda key: "on" if self.cfg.get(key, True) else "off"  # noqa: E731
        action = select(
            "Settings",
            [
                choice(
                    "Currency",
                    "currency",
                    f"{self.cfg.get('display.currency')} (rate {self.cfg.get('display.usd_rate')})",
                ),
                choice("Colour theme", "theme", str(self.cfg.get("display.theme", "dark"))),
                choice("Save chat history", "history", on("chat.history")),
                choice(
                    "Default system prompt",
                    "system",
                    (str(self.cfg.get("chat.system_prompt")) or "none")[:30],
                ),
                choice("Update check", "updates", on("updates.check")),
                choice("Price list download", "catalog", on("network.catalog")),
                choice("Show all settings", "show"),
                choice("Where files are stored", "path"),
                choice("Back", BACK),
            ],
        )
        if action == "currency":
            cur = select(
                "Currency",
                [choice(c, c) for c in ("USD", "INR", "EUR", "GBP")] + [choice("Other…", "other")],
            )
            if cur == "other":
                cur = text("Currency code, e.g. AED")
            if not cur:
                return
            rate = (
                "1"
                if cur == "USD"
                else text(
                    f"How many {cur} per 1 USD?", default=str(self.cfg.get("display.usd_rate"))
                )
            )
            if rate:
                self.run_safely(cli.config_set, "display.currency", cur.upper())
                self.run_safely(cli.config_set, "display.usd_rate", rate)
        elif action == "theme":
            theme = select(
                "Colour theme",
                [
                    choice("Dark", "dark", "for dark terminals"),
                    choice("Light", "light", "for light terminals"),
                    choice("Auto", "auto", "best effort, falls back to dark"),
                    choice("Back", BACK),
                ],
            )
            if theme in (None, BACK):
                return
            self.run_safely(cli.config_set, "display.theme", theme)
        elif action in ("history", "updates", "catalog"):
            key = {
                "history": "chat.history",
                "updates": "updates.check",
                "catalog": "network.catalog",
            }[action]
            value = "false" if self.cfg.get(key, True) else "true"
            self.run_safely(cli.config_set, key, value)
        elif action == "system":
            value = text(
                "System prompt for new chats (empty to clear)",
                default=str(self.cfg.get("chat.system_prompt") or ""),
            )
            if value is not None:
                self.cfg.set("chat.system_prompt", value)
                self.cfg.save()
                success("System prompt updated" if value else "System prompt cleared")
        elif action == "show":
            self.run_safely(cli.config_show)
        elif action == "path":
            self.run_safely(cli.config_path_cmd)

    def do_upgrade(self) -> None:
        code = upgrade.start_upgrade(self.console)
        if code == 0 and not upgrade.is_standalone():
            raise SystemExit(0)  # restart needed to use the new version

    def do_doctor(self) -> None:
        from kunji.cli import doctor

        self.run_safely(doctor, as_json=False)


def run_home() -> None:
    if not keystore.backend_available():
        hint("  Note: no OS keychain found; keys must come from environment variables.")
    Home().run()


__all__ = ["Home", "run_home"]
