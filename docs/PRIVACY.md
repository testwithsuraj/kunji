# Privacy

Short version: **your keys and prompts go only to the AI provider you chose.** Kunji has no
servers in the path of your conversations.

## What leaves your machine

| Request | When | What is sent | Turn off |
| --- | --- | --- | --- |
| Your provider's API | When you chat, ask, compare, list models | Your prompt + your key, to that provider only. For Azure OpenAI that is `<your resource>.openai.azure.com` (or your `providers.azure.base_url`); for SambaNova Cloud it is `api.sambanova.ai`. The text of a `KUNJI.md` / `AGENTS.md` found in your repo is part of the system prompt | `--no-project`, or `kunji config set chat.project_file false` |
| Your provider's API | When you chat, ask, compare, list models | Your prompt + your key, to that provider only. The text of a `KUNJI.md` / `AGENTS.md` found in your repo is part of the system prompt | `--no-project`, or `kunji config set chat.project_file false` |
| Your provider's API | When you chat, ask, compare, list models | Your prompt + your key, to that provider only (for Amazon Bedrock, `bedrock-runtime.<region>.amazonaws.com`). The text of a `KUNJI.md` / `AGENTS.md` found in your repo is part of the system prompt | `--no-project`, or `kunji config set chat.project_file false` |
| Your provider's API (`kunji do`) | When you run `kunji do` | Your request, the shell and OS names, and the current and home folders (stop the folders with `kunji config set do.share_cwd false`). Never environment variables. The command you approve runs locally with API keys removed from its environment | — |
| `oauth2.googleapis.com/token` (or the `token_uri` in your service account file) | **Only if you use Google Vertex AI with a service account file**, about once an hour | A short-lived sign-in token request signed with that file's private key. The key itself is never sent | Don't use `vertex`, or sign in with `gcloud` instead |
| `pypi.org/pypi/kunji/json` | At most once a day | Nothing about you (plain GET) | `kunji config set updates.check false` |
| `openrouter.ai/api/v1/key` | When you run `kunji keys test` or `kunji providers status` with an OpenRouter key | Your OpenRouter key, to OpenRouter only | Don't run those commands for OpenRouter |
| `openrouter.ai/api/v1/models` | At most once a day | Nothing about you (plain GET, public price list) | `kunji config set network.catalog false` |
| `raw.githubusercontent.com/…/catalog/pricing.json` | At most once a day | Nothing about you | `kunji config set network.catalog false` |
| `127.0.0.1` ports 11434, 1234, 8080, 8000, 1337 | **Only when you run `kunji providers scan`, or say yes when first-run setup offers to look** | A plain `GET /v1/models` to your own computer (never the LAN, never through a proxy). Nothing leaves your machine | Don't run the command, and answer no at the first-run prompt |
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

## Provider plugins

kunji itself makes no extra network calls for plugins. A plugin you install and allow
(`plugins.allow`) is code from its author and decides for itself what it sends and where; kunji
loads none by default, and `plugins.enabled = false` turns them all off. See
[Write a provider plugin](WRITING_PLUGINS.md).

## What stays on your machine

- API keys — in your OS keychain, or, if you choose `keys.backend = "file"`, encrypted in
  `data/keys.enc` (see "Encrypted key file" below).
- Settings, usage ledger, chat input history, caches — in your user folders
  (`kunji config path`). Delete them any time.
- Saved chats — in `data/chats/` (one file per chat, with the model, token counts, cost and time
  of each answer, and for a chat made with `/branch` the id of the chat it was copied from; none
  of that is sent to a provider). Delete with `kunji history delete`,
  remove old ones with `kunji history prune --older-than 30d` (or automatically with
  `chat.keep_days`), or stop saving with `kunji config set chat.history false`
  (or for one chat: `kunji chat --no-history`, which also keeps prompts out of the saved
  ↑ input history; ↑ recalls them only until the chat ends).
- Encrypted chats (optional, off by default) — with `kunji config set chat.encrypt true`, new chats
  are saved as `<id>.kenc` files, encrypted with AES-256-GCM using a random key kept in your OS
  keychain (or in `KUNJI_CHAT_KEY` where there is no keychain). Turn on the setting, then run
  `kunji history encrypt` to convert chats you already have; `kunji history decrypt` reverses it.
  What this protects: someone who reads or copies your data folder (a shared computer, a backup,
  a synced folder) sees no titles, prompts, answers, model names or timestamps of creation.
  What it does not protect:
  - Malware running as you, or anyone logged in as you with the keychain unlocked. They can ask
    the keychain for the key like kunji does.
  - The chat id, the time of the last message and the approximate size of each chat stay visible
    (sorting and `prune` need them), so the number of chats and when they were used show.
  - The ↑ input history (`history.txt`) keeps your typed prompts in plain text. Use
    `kunji chat --no-history` to keep prompts out of it.
  - `kunji history export` and `/save` write plain files by design.
  - Plain copies from before you encrypted can survive in free disk blocks, on an SSD, or in
    backups. Encrypting later does not scrub them.
  - **No key, no chats.** If the keychain entry is lost, the chats can't be opened by anyone,
    including us. Back it up with `kunji history key export` and store it somewhere private.
    Kunji never deletes or overwrites a chat it can't open; `kunji history` tells you how many
    there are, and `kunji history key import` brings them back.
  - The search index (below) keeps chat text in plain SQLite, so it is not built or used while
    encryption is on, and turning encryption on deletes it. `kunji history search` then reads
    each chat, which is slower with very large histories.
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
- The secret warning — before a message or attached file is sent, kunji looks for likely API
  keys, tokens, private keys and your own stored provider keys with regular expressions on this
  computer. Nothing is sent anywhere for this check. Matches are shown masked and are never
  written to saved chats or the chat title (they are replaced with `[REDACTED]`), even if you
  choose **Send anyway**. Turn it off with `kunji config set security.secret_scan false`.
- Your saved prompts — Markdown files in the `prompts` folder (`kunji prompts path`).
- Files you attach with `/file` or `-f` are read locally and sent only to the provider you
  are chatting with. Images are sent the same way (base64 inside the request) but are never
  saved: a saved chat keeps only each image's file name, type, size and SHA-256 checksum, so
  chat files stay small and no picture ends up on disk. Resuming such a chat does not send the
  images again. `@commit` runs `git diff` on your computer; nothing else is executed.

## The install id

A random UUID created on first use (`data/install_id`). It is not derived from your
hardware or account and can be deleted at any time; a new one is created.

## Encrypted key file

If your system has no OS keychain (a headless server, a minimal container), run
`kunji keys migrate --to file`. Keys then live in `data/keys.enc`, encrypted with AES-256-GCM
under a key derived from your passphrase with scrypt (n=2^17, r=8, p=1, random salt). The file
is created with permissions `0600` and is rewritten atomically, so a crash never leaves half a
file.

The passphrase is asked once per session, or read from `KUNJI_KEYS_PASSPHRASE` for scripts. It is
never written to disk. A wrong passphrase gives an error and leaves the file untouched.

What this protects against: someone who copies the file (a backup, a stolen disk, a shared
folder) and does not know the passphrase. Its strength depends on your passphrase.

What it does not protect against: malware or another process running as you (it can read the
passphrase from memory, the environment or your keystrokes), anyone who knows the passphrase,
and a weak passphrase. If you lose the passphrase the keys cannot be recovered; add them again.
`KUNJI_KEYS_PASSPHRASE` is visible to every process in that environment, so prefer the prompt on
shared machines. The OS keychain is the better choice where one exists.
