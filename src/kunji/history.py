"""Saved conversations. Stored only on this computer, in the data folder (`chats/`).

Turn off with:  kunji config set chat.history false
"""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import sys
import time
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path

from kunji import chatcrypto, history_index, keystore
from kunji.catalog import fmt_money
from kunji.config import Config, ConfigError, atomic_write, data_dir, ensure_dir

PLAIN = ".json"
ENCRYPTED = ".kenc"  # a chat encrypted with chat.encrypt; older kunji versions ignore the suffix


class HistoryError(Exception):
    def __init__(self, message: str, hint: str = ""):
        super().__init__(message)
        self.hint = hint


@dataclass
class ChatRecord:
    id: str
    model: str
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    title: str = ""
    system: str = ""
    # [{"role": "user", "content": "…"}]. Answers may also carry "meta": {"model", "input_tokens",
    # "output_tokens", "estimated", "cost_usd", "elapsed"}. Old chats have no "meta".
    # A user message with images also has "images": [{"name", "media_type", "size", "sha256"}]:
    # a reference only, never the image data. Old chats have no "images".
    messages: list[dict] = field(default_factory=list)
    # Set on a chat made by /branch: the id of the chat it was copied from, and how many of that
    # chat's messages it started with. Old chats have neither.
    parent_id: str | None = None
    branch_at: int | None = None

    @property
    def turns(self) -> int:
        return sum(1 for m in self.messages if m.get("role") == "user")


def chats_dir() -> Path:
    return data_dir() / "chats"


def chat_files(folder: Path | None = None) -> list[Path]:
    """Every chat file, plain or encrypted (not temporary files)."""
    folder = folder or chats_dir()
    if not folder.is_dir():
        return []
    return [
        p for p in folder.iterdir() if p.suffix in (PLAIN, ENCRYPTED) and not p.name.startswith(".")
    ]


def _paths_for(chat_id: str) -> list[Path]:
    return [p for p in (chats_dir() / f"{chat_id}{s}" for s in (ENCRYPTED, PLAIN)) if p.exists()]


def _encrypt_setting() -> bool:
    """chat.encrypt, raising ConfigError if the settings file can't be read."""
    return Config.load().get("chat.encrypt", False) is True


def encrypt_enabled() -> bool:
    try:
        return _encrypt_setting()
    except ConfigError:
        return False


@contextmanager
def _chats_lock() -> Iterator[None]:
    """Serialize saving a chat with converting chats, across processes. Without it a conversion
    could delete a plain chat that a running session had just saved more messages to."""
    folder = chats_dir()
    ensure_dir(folder)
    with open(folder / ".chats.lock", "a+b") as fh:
        if sys.platform == "win32":
            import msvcrt

            fh.seek(0)
            while True:
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    continue
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _index_allowed() -> bool:
    """The search index keeps chat text in plain SQLite, so it is not used with encryption: not
    while chat.encrypt is on and not while any encrypted chat exists (it would miss them)."""
    try:
        if _encrypt_setting():
            return False
    except ConfigError:
        return False  # can't tell, so keep chat text out of the index
    return not any(p.suffix == ENCRYPTED for p in chat_files())


def new_record(model: str, system: str = "") -> ChatRecord:
    while True:
        chat_id = secrets.token_hex(3)
        if not _paths_for(chat_id):
            return ChatRecord(id=chat_id, model=model, system=system)


def make_title(text: str, limit: int = 60) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def _drops_text(old: ChatRecord | None, new: ChatRecord) -> bool:
    """True if saving `new` over `old` removes or rewrites any message text."""
    if old is None:
        return False
    before = [m.get("content") for m in old.messages]
    after = [m.get("content") for m in new.messages]
    return after[: len(before)] != before


def save(record: ChatRecord, index_dirty: list[bool] | None = None) -> None:
    """Write a chat. If this save removed text and the search index may still hold it, append
    True to `index_dirty` so the caller can warn."""
    record.updated = time.time()
    if not record.title:
        first = next((m["content"] for m in record.messages if m.get("role") == "user"), "")
        record.title = make_title(first) or "Untitled chat"
    folder = chats_dir()
    plain, sealed = folder / f"{record.id}{PLAIN}", folder / f"{record.id}{ENCRYPTED}"
    with _chats_lock():
        # Decided under the lock so a conversion that finished meanwhile is seen, not undone.
        # A chat that is already encrypted stays encrypted, even if chat.encrypt was turned off.
        try:
            encrypt = _encrypt_setting() or sealed.exists()
        except ConfigError as exc:
            # Fail closed: guessing "off" would write this chat as plain text.
            if not sealed.exists():
                raise HistoryError(
                    f"This chat can't be saved: the settings can't be read ({exc}).",
                    hint="Fix the settings file (kunji config path), then keep chatting.",
                ) from exc
            encrypt = True
        path = sealed if encrypt else plain
        old = None
        if index_dirty is not None and _paths_for(record.id):
            old = _read(_paths_for(record.id)[0])
        if encrypt:
            try:
                key = keystore.get_chat_key()
            except keystore.KeyStoreError as exc:
                raise HistoryError(str(exc), hint=exc.hint) from exc
            if key is None:
                raise HistoryError(
                    "This chat can't be saved: chat.encrypt is on but there is no chat key.",
                    hint="Restore it with: kunji history key import   (or set KUNJI_CHAT_KEY)",
                )
            data = chatcrypto.encrypt(asdict(record), key)
        else:
            data = json.dumps(asdict(record), ensure_ascii=False).encode("utf-8")
        atomic_write(path, data)
        if encrypt:
            plain.unlink(missing_ok=True)  # an older plain copy of this chat is now out of date
    if not _index_update(path, record) and _drops_text(old, record) and index_dirty is not None:
        index_dirty.append(True)


class _Key:
    """The chat key, fetched from the keychain at most once per operation."""

    def __init__(self) -> None:
        self._loaded = False
        self._key: bytes | None = None

    def get(self) -> bytes | None:
        if not self._loaded:
            self._loaded = True
            try:
                self._key = keystore.get_chat_key()
            except keystore.KeyStoreError:
                self._key = None
        return self._key


def _load(path: Path, key: _Key) -> tuple[ChatRecord | None, bool]:
    """(chat, locked). `locked` is True for an encrypted chat that can't be opened: the key is
    missing or wrong, or the file is damaged, edited or renamed. Such files are left alone."""
    sealed = path.suffix == ENCRYPTED
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, sealed
    try:
        if chatcrypto.is_envelope(data):
            sealed = True
            secret = key.get()
            if secret is None:
                return None, True
            data = chatcrypto.decrypt(data, secret, expect_id=path.stem)
        elif sealed:
            return None, True
        return ChatRecord(
            **{k: data[k] for k in ChatRecord.__dataclass_fields__ if k in data}
        ), False
    except chatcrypto.ChatCryptoError:
        return None, True
    except (TypeError, KeyError, AttributeError):
        return None, sealed


def _read(path: Path, key: _Key | None = None) -> ChatRecord | None:
    return _load(path, key or _Key())[0]


def _scan() -> tuple[list[ChatRecord], int]:
    """Every readable chat, newest first, and how many encrypted chats could not be opened."""
    key = _Key()
    found: dict[str, ChatRecord] = {}
    locked = 0
    for path in sorted(chat_files(), key=lambda p: p.suffix != ENCRYPTED):
        record, is_locked = _load(path, key)
        locked += is_locked
        # A chat can briefly exist twice (an interrupted conversion). Keep the newer copy.
        if record and (record.id not in found or record.updated > found[record.id].updated):
            found[record.id] = record
    return sorted(found.values(), key=lambda r: r.updated, reverse=True), locked


def list_all() -> list[ChatRecord]:
    return _scan()[0]


def locked_count() -> int:
    """How many encrypted chats exist that this computer can't open (key missing or wrong)."""
    if not any(p.suffix == ENCRYPTED for p in chat_files()) and not _has_envelope_json():
        return 0
    return _scan()[1]


def _has_envelope_json() -> bool:
    for path in chat_files():
        try:
            if chatcrypto.is_envelope(json.loads(path.read_text(encoding="utf-8"))):
                return True
        except (OSError, ValueError):
            continue
    return False


def locked_note(count: int) -> str:
    return (
        f"{count} chat{' is' if count == 1 else 's are'} encrypted and the key is missing or wrong."
    )


def recent(limit: int = 8) -> list[ChatRecord]:
    """The newest saved chats, reading only `limit` files (cheap with thousands of chats)."""
    folder = chats_dir()
    if not folder.is_dir():
        return []
    try:
        files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return []
    records = [r for p in files[: limit * 2] if (r := _read(p))]
    return sorted(records, key=lambda r: r.updated, reverse=True)[:limit]


def latest() -> ChatRecord | None:
    records = list_all()
    return records[0] if records else None


def find(prefix: str) -> ChatRecord:
    prefix = prefix.strip().lower()
    if not prefix:
        raise HistoryError("Which chat?", hint="See ids with: kunji history")
    matches = [r for r in list_all() if r.id.startswith(prefix)]
    if not matches:
        if locked := locked_count():
            raise HistoryError(
                f"No readable chat with id {prefix}. {locked_note(locked)}",
                hint="Restore the key with: kunji history key import   (or set KUNJI_CHAT_KEY)",
            )
        raise HistoryError(f"No saved chat with id {prefix}.", hint="See ids with: kunji history")
    if len(matches) > 1:
        raise HistoryError(
            f"More than one chat starts with {prefix}.", hint="Type more characters."
        )
    return matches[0]


@dataclass
class Hit:
    record: ChatRecord
    snippet: str
    match: tuple[int, int] | None = None  # where the search text sits in `snippet`, to highlight


def _find(text: str, needle: str) -> tuple[int, int] | None:
    """Where lower-case `needle` sits in `text` (any case), as positions in `text` itself.

    Lower-casing can change a text's length (`İ` becomes two characters), so positions found in
    the lower-cased copy are mapped back to the original characters.
    """
    lowered = text.lower()
    pos = lowered.find(needle)
    if pos == -1:
        return None
    if len(lowered) == len(text):
        return pos, pos + len(needle)
    owner: list[int] = []  # for each lower-cased character, the original character it came from
    for i, char in enumerate(text):
        owner.extend([i] * len(char.lower()))
    return owner[pos], owner[pos + len(needle) - 1] + 1


def _match(record: ChatRecord, needle: str) -> Hit | None:
    """The first place `needle` (already lower case) occurs in a chat: its title, else a message."""
    if span := _find(record.title, needle):
        return Hit(record, record.title, span)
    for m in record.messages:
        content = str(m.get("content", ""))
        if span := _find(content, needle):
            start = max(0, span[0] - 30)
            snippet = ("…" if start else "") + " ".join(content[start : span[1] + 40].split()) + "…"
            return Hit(record, snippet, _find(snippet, needle))
    return None


def search(text: str, limit: int = 30) -> list[Hit]:
    """Chats whose title or messages contain `text` (any case). Uses the search index when it can.

    The index gives the best matches first. Without it (FTS5 missing, a very short search, or any
    index trouble) every chat is read and the newest matches come first.
    """
    needle = text.strip().lower()
    if not needle:
        return []
    if (
        len(needle) >= history_index.MIN_QUERY_CHARS
        and history_index.available()
        and _index_allowed()
    ):
        try:
            return _search_indexed(needle, limit)
        except sqlite3.Error as exc:
            _index_failed(exc)
        except (OSError, _IndexNotAllowed):
            pass
    return _search_scan(needle, limit)


def _search_scan(needle: str, limit: int) -> list[Hit]:
    hits: list[Hit] = []
    for record in list_all():
        if hit := _match(record, needle):
            hits.append(hit)
        if len(hits) >= limit:
            break
    return hits


class _IndexNotAllowed(Exception):
    pass


def _search_indexed(needle: str, limit: int) -> list[Hit]:
    folder = chats_dir()
    hits: list[Hit] = []
    with closing(history_index.connect()) as conn:
        # Building the index holds the chats lock and re-checks eligibility under it, so it can't
        # run between a conversion dropping the index and writing the first encrypted chat.
        with _chats_lock():
            if not _index_allowed():
                raise _IndexNotAllowed
            history_index.sync(conn, folder, _read)
        for stem in history_index.candidates(conn, needle):
            record = _read(folder / f"{stem}.json")
            # The file is the truth: skip chats that changed or vanished since they were indexed.
            if record and (hit := _match(record, needle)):
                hits.append(hit)
                if len(hits) >= limit:
                    break
    return hits


def _index_failed(exc: sqlite3.Error) -> None:
    """Throw away a damaged index so the next search rebuilds it. A busy one is left alone."""
    if not (isinstance(exc, sqlite3.OperationalError) and "lock" in str(exc).lower()):
        history_index.drop()


def _index_update(path: Path, record: ChatRecord) -> bool:
    """Keep an existing index current after a save. Never fails the save.

    Returns False if the index could not be updated and could not be deleted either, so it may
    still hold text this save removed.

    If the index can't be updated (busy, damaged), it may still hold text this save removed, so it
    is deleted. It is only a cache and is rebuilt by the next search.
    """
    if not history_index.available() or not _index_allowed():
        # An index built by a Python that has FTS5 may still be here; it can't be updated. With
        # encryption on it must not keep chat text at all.
        return history_index.drop()
    if not history_index.exists():
        return True
    try:
        with closing(history_index.connect()) as conn:
            history_index.upsert(conn, path, _read)
        return True
    except (sqlite3.Error, OSError):
        return history_index.drop()


def _index_forget(stems: list[str]) -> bool:
    """Remove chats from the index. False if their text may still be in the index file.

    When the index can't be cleaned (locked by another process, damaged), the whole index is
    deleted instead: it is only a cache and is rebuilt by the next search.
    """
    if not stems:
        return True
    if not history_index.available():
        # An index built by a Python that has FTS5 may still hold the text; it can't be edited.
        return history_index.drop()
    if not history_index.exists():
        return True
    try:
        with closing(history_index.connect()) as conn:
            history_index.forget(conn, stems)
        return True
    except (sqlite3.Error, OSError):
        return history_index.drop()


def drop_index() -> bool:
    """Delete the search index. False if it could not be removed (it may hold chat text)."""
    return history_index.drop()


def reindex() -> int:
    """Throw the search index away and build it again from the chat files. Returns chats indexed."""
    if not history_index.available():
        raise HistoryError(
            "This computer's SQLite has no full-text search (FTS5).",
            hint="Search still works, it just reads every chat each time.",
        )
    if not _index_allowed():
        history_index.drop()
        raise HistoryError(
            "The search index is not used while chats are encrypted.",
            hint="It would keep chat text in plain SQLite.",
        )
    try:
        with _chats_lock():  # same as search: never build it while a conversion is running
            if not _index_allowed():
                history_index.drop()
                raise HistoryError("The search index is not used while chats are encrypted.")
            history_index.drop()
            with closing(history_index.connect()) as conn:
                history_index.sync(conn, chats_dir(), _read)
                return int(conn.execute("SELECT count(*) FROM files").fetchone()[0])
    except (sqlite3.Error, OSError) as exc:
        raise HistoryError(f"Couldn't build the search index: {exc}") from exc


@dataclass
class Conversion:
    converted: int = 0
    skipped: int = 0  # already in the wanted form
    failed: list[tuple[str, str]] = field(default_factory=list)  # (chat id or file name, why)


def convert(to_encrypted: bool) -> Conversion:
    """Encrypt every plain chat, or decrypt every encrypted one.

    Each chat is written under its new name, read back and compared, and only then is the old
    file removed. A failure or an interruption leaves the old file in place, so running it again
    finishes the job. Chats that can't be converted are reported, never deleted.
    """
    result = Conversion()
    key: bytes | None
    if to_encrypted:
        # The index holds chat text in plain SQLite, so it goes first. If it can't be removed,
        # converting would leave readable copies of the chats behind, so stop.
        if not history_index.drop():
            raise HistoryError(
                "The search index could not be deleted, so it still holds your chat text.",
                hint=f"Close other kunji processes and delete {history_index.index_path()}, "
                "then run this again.",
            )
        try:
            key = keystore.create_chat_key()
        except keystore.KeyStoreError as exc:
            raise HistoryError(str(exc), hint=exc.hint) from exc
    else:
        try:
            key = keystore.get_chat_key()
        except keystore.KeyStoreError as exc:
            raise HistoryError(str(exc), hint=exc.hint) from exc
        if key is None and any(p.suffix == ENCRYPTED for p in chat_files()):
            raise HistoryError(
                "There is no chat key, so encrypted chats can't be opened.",
                hint="Restore it with: kunji history key import   (or set KUNJI_CHAT_KEY)",
            )
    box = _Key()
    # Directory order is arbitrary: a chat converted just now must not also be counted as skipped.
    converted_ids: set[str] = set()
    for path in chat_files():
        old_form, new_form = (PLAIN, ENCRYPTED) if to_encrypted else (ENCRYPTED, PLAIN)
        if path.suffix != old_form:
            if (
                path.suffix == new_form
                and path.stem not in converted_ids
                and not path.with_suffix(old_form).exists()
            ):
                result.skipped += 1
            continue
        with _chats_lock():
            record, locked = _load(path, box)
            if record is None:
                result.failed.append((path.name, "can't be opened" if locked else "can't be read"))
                continue
            target = path.with_suffix(new_form)
            try:
                if to_encrypted:
                    assert key is not None
                    data = chatcrypto.encrypt(asdict(record), key)
                else:
                    data = json.dumps(asdict(record), ensure_ascii=False).encode("utf-8")
                existing = _read(target, box) if target.exists() else None
                if target.exists() and existing is None:
                    result.failed.append((path.name, f"{target.name} exists and can't be opened"))
                    continue
                if existing is not None and existing.updated > record.updated:
                    pass  # the other copy is newer (a save landed after an earlier run): keep it
                elif existing != record:
                    atomic_write(target, data)
                    if _read(target, box) != record:
                        target.unlink(missing_ok=True)
                        raise OSError("the copy did not read back the same")
                path.unlink()
                result.converted += 1
                converted_ids.add(path.stem)
            except OSError as exc:
                result.failed.append((path.name, exc.strerror or str(exc)))
    if to_encrypted:
        # A search may have rebuilt the index from plain chats before the first encrypted one was
        # written. Once one exists no search builds it again, so drop it now, under the lock.
        with _chats_lock():
            if not history_index.drop():
                raise HistoryError(
                    "The search index could not be deleted, so it still holds your chat text.",
                    hint=f"Close other kunji processes and delete {history_index.index_path()}.",
                )
    return result


def delete(chat_id: str, index_dirty: list[bool] | None = None) -> ChatRecord:
    """Delete a chat. If its text may remain in the search index, `True` is appended to
    `index_dirty` so the caller can warn."""
    record = find(chat_id)
    for path in _paths_for(record.id):
        path.unlink(missing_ok=True)
    if not _index_forget([record.id]) and index_dirty is not None:
        index_dirty.append(True)
    return record


def delete_all(index_dirty: list[bool] | None = None) -> int:
    """Delete every chat. If the search index could not be removed, `True` is appended to
    `index_dirty` so the caller can warn."""
    count = 0
    for path in chat_files():
        path.unlink(missing_ok=True)
        count += 1
    # Nothing is left to search; the index is rebuilt when a chat is saved and searched.
    if not history_index.drop() and index_dirty is not None:
        index_dirty.append(True)
    return count


DURATION_FORMS = "7d (days), 4w (weeks), 6m (months of 30 days), 1y (years of 365 days)"
_UNIT_DAYS = {"d": 1, "w": 7, "m": 30, "y": 365}
_DURATION = re.compile(r"(\d+)([a-z]*)")
MAX_PRUNE_DAYS = 100 * 365  # 100 years: more than any chat history, far below time overflow


def parse_duration(text: str) -> float:
    """Turn '30d', '4w', '6m' or '1y' into seconds. Raises HistoryError for anything else."""
    raw = str(text).strip().lower()
    match = _DURATION.fullmatch(raw)
    if not match or not match.group(2) or match.group(2) not in _UNIT_DAYS:
        raise HistoryError(
            f"Can't read '{text}' as a length of time.",
            hint=f"Use a whole number and a unit: {DURATION_FORMS}.",
        )
    digits = match.group(1).lstrip("0") or "0"
    number = int(digits) if len(digits) <= 9 else MAX_PRUNE_DAYS + 1  # huge: rejected below
    if number <= 0:
        raise HistoryError(
            f"The length of time must be more than zero (got '{text}').",
            hint=f"Examples: {DURATION_FORMS}.",
        )
    days = number * _UNIT_DAYS[match.group(2)]
    if days > MAX_PRUNE_DAYS:
        raise HistoryError(
            f"'{text}' is too long a time (the limit is 100 years).",
            hint=f"Examples: {DURATION_FORMS}.",
        )
    return days * 86400.0


@dataclass
class Stale:
    """A chat file that was older than `cutoff` when it was listed."""

    path: Path  # the file that was actually read, never rebuilt from the id inside it
    record: ChatRecord
    cutoff: float


@dataclass
class PruneResult:
    deleted: int = 0
    skipped: int = 0  # changed since listed (used again), so kept
    failed: list[tuple[Path, str]] = field(default_factory=list)
    index_clean: bool = True  # False: deleted chats' text may still be in the search index


def older_than(seconds: float, keep: tuple[str, ...] | list[str] = ()) -> list[Stale]:
    """Chats whose last activity (`updated`) is more than `seconds` ago, oldest first."""
    cutoff = time.time() - seconds
    found = []
    key = _Key()
    for path in chat_files():
        record = _read(path, key)  # a chat that can't be opened (no key) is never pruned
        if record and record.updated < cutoff and record.id not in keep:
            found.append(Stale(path, record, cutoff))
    return sorted(found, key=lambda s: s.record.updated)


def prune(stale: list[Stale]) -> PruneResult:
    """Delete the listed chat files, unless one was used again since it was listed."""
    result = PruneResult()
    removed: list[str] = []
    folder = chats_dir().resolve()
    key = _Key()
    for item in stale:
        path = item.path
        if path.parent.resolve() != folder or path.suffix not in (PLAIN, ENCRYPTED):
            result.failed.append((path, "not inside the chats folder"))
            continue
        current = _read(path, key)
        if current is None:
            if path.exists():
                result.failed.append((path, "could not read chat"))
            else:
                result.skipped += 1  # already deleted by someone else
            continue
        if current.updated >= item.cutoff:
            result.skipped += 1  # saved again since we looked
            continue
        others = [p for p in _paths_for(path.stem) if p != path]  # copy caught mid-conversion
        if any((c := _read(p, key)) is None or c.updated >= item.cutoff for p in others):
            result.skipped += 1  # the other copy is recent (or can't be read): keep the chat
            continue
        try:
            path.unlink()
            for other in others:
                other.unlink(missing_ok=True)
            result.deleted += 1
            removed.append(path.stem)
        except FileNotFoundError:
            result.skipped += 1
        except OSError as exc:
            result.failed.append((path, exc.strerror or type(exc).__name__))
    result.index_clean = _index_forget(removed)
    return result


def auto_prune(keep_days: int, keep: tuple[str, ...] | list[str] = ()) -> int:
    """Startup clean-up for chat.keep_days. Never raises; 0 means off."""
    if keep_days <= 0 or keep_days > MAX_PRUNE_DAYS:
        return 0
    try:
        return prune(older_than(keep_days * 86400.0, keep)).deleted
    except Exception:
        return 0


def answer_meta_text(meta: object, cfg: Config | None = None) -> str:
    """One small line for an answer's saved details. Empty if there are none (old chats)."""
    if not isinstance(meta, dict):
        return ""
    cfg = cfg or Config.load()
    approx = "~" if meta.get("estimated") else ""
    parts = []
    if meta.get("model"):
        parts.append(str(meta["model"]))
    for key, label in (("input_tokens", "in"), ("output_tokens", "out")):
        value = meta.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            parts.append(f"{approx}{value:,} {label}")
    cost = meta.get("cost_usd")
    if isinstance(cost, (int, float)) and not isinstance(cost, bool):
        parts.append(fmt_money(cfg, float(cost)))
    elif parts:
        parts.append("cost unknown")
    elapsed = meta.get("elapsed")
    if isinstance(elapsed, (int, float)) and not isinstance(elapsed, bool):
        parts.append(f"{elapsed:.1f}s")
    if meta.get("interrupted"):
        parts.append("stopped")
    return " · ".join(parts)


def image_note(message: dict) -> str:
    """'[image: shot.png, 48 KB]' for each image reference saved with a message, else ''."""
    refs = message.get("images")
    if not isinstance(refs, list):
        return ""
    names = []
    for ref in refs:
        if isinstance(ref, dict) and isinstance(ref.get("name"), str):
            size = ref.get("size")
            kb = f", {size / 1000:.0f} KB" if isinstance(size, int) and size >= 0 else ""
            names.append(f"[image: {ref['name']}{kb}]")
    return " ".join(names)


def to_markdown(record: ChatRecord, cfg: Config | None = None) -> str:
    stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(record.created))
    lines = [f"# {record.title}", "", f"{record.model} · {stamp} · id {record.id}", ""]
    for m in record.messages:
        who = "You" if m.get("role") == "user" else "Assistant"
        lines += [f"## {who}", "", str(m.get("content", "")), ""]
        if note := image_note(m):
            lines += [f"*{note}*", ""]
        if m.get("role") != "user" and (line := answer_meta_text(m.get("meta"), cfg)):
            lines += [f"<sub>{line}</sub>", ""]
    return "\n".join(lines)


def to_json(record: ChatRecord) -> str:
    return json.dumps(asdict(record), ensure_ascii=False, indent=2) + "\n"
