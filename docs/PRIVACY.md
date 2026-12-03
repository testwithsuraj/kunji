# Privacy

Short version: **your keys and prompts go only to the AI provider you chose.** Kunji has no
servers in the path of your conversations.

## What leaves your machine

| Request | When | What is sent | Turn off |
| --- | --- | --- | --- |
| Your provider's API | When you chat, ask, compare, list models | Your prompt + your key, to that provider only. The text of a `KUNJI.md` / `AGENTS.md` found in your repo is part of the system prompt | `--no-project`, or `kunji config set chat.project_file false` |
| `oauth2.googleapis.com/token` (or the `token_uri` in your service account file) | **Only if you use Google Vertex AI with a service account file**, about once an hour | A short-lived sign-in token request signed with that file's private key. The key itself is never sent | Don't use `vertex`, or sign in with `gcloud` instead |
| `pypi.org/pypi/kunji/json` | At most once a day | Nothing about you (plain GET) | `kunji config set updates.check false` |
| `openrouter.ai/api/v1/models` | At most once a day | Nothing about you (plain GET, public price list) | `kunji config set network.catalog false` |
| `raw.githubusercontent.com/…/catalog/pricing.json` | At most once a day | Nothing about you | `kunji config set network.catalog false` |
| Proxy | Only if you set `network.proxy` or the `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` environment variables (`NO_PROXY` lists exceptions; lower-case names work too) | The requests above, sent through your proxy, which can see the host names (and, for plain `http://` targets, more) | `kunji config unset network.proxy`, unset the environment variables, or set `NO_PROXY=*` |
| kunji cloud check-in | **Only if you set `cloud.url`** | Random install id, kunji version, OS name, license key if you have one | `kunji config set cloud.checkin false` |

**Google Vertex AI** (`vertex`) uses no API key. kunji either runs `gcloud auth print-access-token`
on your machine (a local command; the token stays in memory) or signs in with the service account
file you point it at, as in the table. The access token is kept in memory only, never written to
disk, and sent as the `Authorization` header of your Vertex AI requests: to Google by default, or
to the `providers.vertex.base_url` gateway if you set one (it must use `https://`). Nothing
happens unless you set up or select the `vertex` provider.

**The one-line installer** (`install.sh` / `install.ps1`) downloads
[uv](https://docs.astral.sh/uv/) from `astral.sh`, and through uv, kunji from PyPI and — only
if you don't have Python 3.11+ — a Python build from `github.com` (python-build-standalone).
It sends nothing about you. `kunji upgrade` then uses uv to fetch the new version from PyPI.
Don't want that? Install with `pip install kunji` instead.

Kunji never sends API keys, prompts, answers, file contents or usage history to any kunji
server.

## What stays on your machine

- API keys — in your OS keychain.
- Settings, usage ledger, chat input history, caches — in your user folders
  (`kunji config path`). Delete them any time.
- Saved chats — in `data/chats/` (one file per chat, with the model, token counts, cost and time
  of each answer, and for a chat made with `/branch` the id of the chat it was copied from; none
  of that is sent to a provider). Delete with `kunji history delete`,
  remove old ones with `kunji history prune --older-than 30d` (or automatically with
  `chat.keep_days`), or stop saving with `kunji config set chat.history false`
  (or for one chat: `kunji chat --no-history`, which also keeps prompts out of the saved
  ↑ input history; ↑ recalls them only until the chat ends).
- A search index of your saved chats — `history-index.sqlite3` in the cache folder. It holds a
  copy of the chat text so `kunji history search` is fast. It is rebuilt from the chat files
  whenever it is missing, so deleting it loses nothing; `kunji history delete`, `prune` and
  `delete --all` remove chats from it too, and so does a save that drops text from a chat
  (`/edit`, `/undo`): the index is rewritten so the removed words are not left in the file. If the index is busy (another kunji is
  using it) or can't be cleaned, the whole index file is deleted instead, since it is only a
  cache. The same happens if SQLite can't finish wiping the old data out of its write-ahead
  log (for example, another kunji is searching at that moment). In the rare case that file can't
  be deleted either (Windows won't delete a file another program has open), `kunji history delete`
  (with or without `--all`) and `prune` warn that the index may still hold the text. kunji also
  leaves a small marker file `history-index.sqlite3.stale` beside it, and deletes the index at
  the next search or save that can, before using it. A save that drops text (`/edit`, `/undo`) prints the same warning in the chat.
  If this computer's SQLite has no FTS5, kunji never builds the index, but it still deletes one
  left by a different Python install whenever you delete chats or save a chat.
- Your saved prompts — Markdown files in the `prompts` folder (`kunji prompts path`).
- Files you attach with `/file` or `-f` are read locally and sent only to the provider you
  are chatting with. Images are sent the same way (base64 inside the request) but are never
  saved: a saved chat keeps only each image's file name, type, size and SHA-256 checksum, so
  chat files stay small and no picture ends up on disk. Resuming such a chat does not send the
  images again. `@commit` runs `git diff` on your computer; nothing else is executed.

## The install id

A random UUID created on first use (`data/install_id`). It is not derived from your
hardware or account and can be deleted at any time; a new one is created.
