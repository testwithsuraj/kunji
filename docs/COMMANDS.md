# kunji command guide

Run `kunji` on its own to open the menu: everything below is also there, no typing
needed. Commands are handy for speed and for scripts. Add `--help` to any command for
all its options.

## Before the command

These go before the command and work with all of them.

| Option | What it does |
| --- | --- |
| `--plain` | Screen-reader friendly output: no boxes or live views, answers print once when finished, tables become `label: value` lines. Also `display.plain = true` in the config, or a `TERM=dumb` terminal |
| `-m provider:model` · `--model` | Chat with that model, the same as `kunji chat -m …` |
| `-V` · `--version` | Show the version and exit; add `--verbose` for the Python version and OS |
| `--install-completion` · `--show-completion` | Install shell completion for the current shell, or print it to copy elsewhere |
| `-h` · `--help` | Show the help for `kunji` or for a command |

## Getting started

| Command | What it does |
| --- | --- |
| `kunji` | Open the menu (stays open until you choose Exit) |
| `kunji keys add` | Add a provider: pick one, paste your key, choose a default model |
| `kunji chat` | Start chatting with your default model |
| `kunji doctor` | Check that Python, your keychain and your providers are working; lists provider plugins and whether each loaded |
| `kunji doctor --json` | Same checks as JSON (`name`, `status`, `detail`, `hint`); safe to paste into bug reports, exits 1 if a check failed |
| `kunji upgrade` | Update kunji to the newest version (`--check` only looks, installs nothing) |
| `kunji -m groq:llama-3.3-70b-versatile` | Same as `kunji chat -m …`: start a chat with that model |

## Chatting

| `kunji chat` | New chat |
| `kunji chat -c` | Continue your most recent chat |
| `kunji chat --resume 3fa2c1` | Continue a specific saved chat |
| `kunji chat -m groq:llama-3.3-70b-versatile` | Chat with a specific model |
| `kunji chat -s "Answer in Hindi"` | Chat with a system prompt |
| `kunji chat --system-file reviewer.md` | Read the system prompt from a text file (UTF-8, up to 200 KB, not empty). Can't be combined with `-s` |
| `kunji chat --no-project` · `kunji ask --no-project` | Skip the `KUNJI.md` / `AGENTS.md` file of the current repo. Turn it off for good with `chat.project_file = false` |
| `kunji chat --no-history` | Private chat: nothing is saved to your chats folder, and your typed prompts are not added to the saved ↑ input history (↑ recalls them only until the chat ends) |
| `kunji do "find files over 100 MB"` | Propose one shell command, show it with its risks, and run it only if you choose Run (Edit or Cancel otherwise). `--dry-run`, `--shell`, `-m`, `--no-history`. See [shell-mode.md](shell-mode.md) |
| `kunji ask "What is a closure?"` | One question, one answer, no chat |
| `kunji ask -f app.py "What does this do?"` | Ask about a file (repeat `-f` to attach more) |
| `kunji ask --raw "Write a haiku" > poem.txt` | Plain text output, with no formatting. This is already the default when output is piped |
| `kunji ask -f error.png "What's wrong here?"` | Ask about an image (PNG, JPEG, WebP or GIF; needs a vision model) |
| `kunji ask --system-file persona.txt "hello"` | One question with the system prompt read from a file (same rules as `kunji chat --system-file`) |
| `kunji ask --max-cost 0.50 "…"` | Stop once the run's estimated cost passes 0.50 (display currency), so the final charge can be slightly higher; a turn whose input alone would pass the cap is not sent. Also on `chat` and `compare`. Exits with code 3 when the cap is hit (a chat ends); the partial answer is kept |
| `kunji ask --json-schema invoice.json "Extract the fields" < invoice.txt` | Answer with JSON that matches the JSON Schema in `invoice.json`; only the JSON goes to stdout, so it pipes into `jq`. OpenAI-compatible providers (including Gemini) get `response_format: json_schema`; Anthropic is forced to call a tool with your schema. The answer is checked locally; if it fails, the model gets the error and one more try, then kunji exits 4. Providers that cannot enforce a schema (DeepSeek) and models that reject structured output give a clear error. Exits 2 for an unreadable or invalid schema |
| `kunji ask --json "List three colours"` | Same, for any valid JSON object (no schema). Can't be combined with `--json-schema` |
| `npm test 2>&1 \| kunji ask "Why does this fail?"` | Send any command's output |
| `kunji ask --allow-secrets "..."` | `ask` stops with exit code 2 when the question, piped text or a `-f` file looks like it holds a secret (API key, token, private key). This flag sends anyway. Turn the check off with `kunji config set security.secret_scan false`. In chat you are asked instead: **Redact and send**, **Send anyway** or **Cancel** |

### Inside a chat

| Type | What it does |
| `/model groq:llama-3.3-70b-versatile` | Switch model; the conversation carries over (Tab completes) |
| `/models` or `/models llama` | List the current provider's models |
| `/file app.py` | Attach a text file, or a PNG/JPEG/WebP/GIF image for vision models, to your next message (Tab completes paths) |
| `/file` · `/file clear` | See or remove attached files |
| `/copy` | Copy the latest answer to the clipboard |
| `@explain this error: …` | Use a saved prompt |
| `/prompts` | List saved prompts |
| `/history` or `/history docker` | Recent chats, or search them |
| `/cost` | What this chat and today have cost |
| `/context` | Show which project instructions file (`KUNJI.md` / `AGENTS.md`) is loaded for this chat |
| `/tokens` | Roughly how many tokens the next message sends, and what that input costs |
| `/system You are concise.` | Set the system prompt (`/system off` clears it) |
| `/think low` | Set reasoning effort for this chat: `off`, `low`, `medium` or `high` (default from `chat.reasoning`). Reasoning models only |
| `/thoughts` | Show the full reasoning behind the last answer |
| `/system You are concise.` | Set the system prompt (`/system off` clears it; `/system @reviewer` uses a saved prompt, and `/system` alone shows the current one) |
| `/retry` | Ask again for a new answer |
| `/retry openai:gpt-4o` | Ask again with that model for this one answer, then go back to the current model |
| `/edit` | Edit your last message in your editor (`$VISUAL` or `$EDITOR`), then resend it |
| `/undo` | Remove your last question and its answer, and update the saved chat. Repeat to go back further. Tokens and cost already spent are not refunded: `/cost` and your usage history stay as they were |
| `/branch` | Save the conversation so far as a new chat and continue in it, so you can try another direction. The original stays as it was. Not available in `--no-history` chats or with `chat.history` off (nothing is saved to keep the original) |
| `/copy` | Copy the latest answer to the clipboard. `/copy code` copies its last code block, `/copy code 2` the block shown as `[2]` in its header, `/copy all` the whole answer |
| `/new` | Start a fresh conversation |
| `/save notes.md` | Export this chat as a Markdown file |
| `/help` | All commands and shortcuts |
| `/exit` or Ctrl+D | Leave the chat (back to the menu if you came from it) |

Keys: Enter sends, Alt+Enter or Ctrl+J adds a new line, ↑ recalls earlier messages,
Ctrl+R searches them (type part of a message, Enter puts it back in the input), Ctrl+C stops an
answer.

Ctrl+K opens the command palette: type a few letters (they only need to appear in order, so `mdl`
finds `/model`) to search slash commands, saved `@prompts`, models, aliases and recent chats, each
with a one-line description and its keyboard shortcut when it has one. ↑/↓ choose, Enter runs the
item (or puts it in the input when it needs more from you, like `/file` or a prompt), Esc closes
it. In a terminal that cannot draw it (piped input, `TERM=dumb`) Ctrl+K does nothing; `/help`
still lists everything.

## Saved prompts

| `kunji @commit` | Write a commit message from your staged git changes |
| `kunji @explain "…"` | Explain code, an error or a concept |
| `git diff \| kunji @review` | Review changes for bugs and security issues |
| `kunji @fix -f app.py` | Find the bug in a file and show the fix |
| `kunji @summarize -f notes.txt` | Summarize text in a few bullet points |
| `kunji @translate "to Hindi: good morning"` | Translate text |
| `kunji prompts` | List all prompts |
| `kunji prompts add standup` | Create your own (opens your editor) |
| `kunji prompts add standup -t "Turn into a standup update: {input}"` | Create one in a single line |
| `kunji prompts show explain` | Print a prompt's text |
| `kunji prompts path` | Show the folder where your prompts are stored |
| `kunji prompts edit explain` | Change a prompt (editing a built-in saves your own copy) |
| `kunji prompts remove standup` | Delete your prompt |
| `kunji prompts export standup > p.toml` | Share your prompts as a TOML file (no names: all of yours); warns over 1 MB, the import limit; `-o file` writes it private (0600) |
| `kunji prompts import p.toml` | Add prompts from a file; asks before replacing (`--yes` skips) |

In your own prompts, `{input}` is replaced by the text you give, and `{git_diff}` by your
staged git changes.

## Saved chats

| `kunji history` | List saved chats, newest first (`-n 50` shows more than the default 20) |
| `kunji history search docker` | Find chats by words in the title or messages. Best matches first, with the match highlighted. Uses a search index (built on first use) so it stays fast with thousands of chats; searches shorter than 3 characters read every chat instead |
| `kunji history reindex` | Rebuild the search index from your saved chats. It is only a cache: safe to delete, and rebuilt automatically when missing or out of date |
| `kunji history show 3fa2c1` | Print a chat (and, for a chat made with `/branch`, which chat and message it branched from) |
| `kunji history export 3fa2c1` | Save a chat as a Markdown file (`kunji-chat-3fa2c1.md`) |
| `kunji history export 3fa2c1 --format json` | Save the whole chat as JSON for other tools (`id`, `model`, `created`, `updated`, `title`, `system`, `messages`) in `kunji-chat-3fa2c1.json`. `--format md` is the default; `-o` picks the file name. Exported files are readable only by you (mode 0600 on macOS and Linux) |
| `kunji history encrypt` | Encrypt the chats you already have (turn on new ones with `kunji config set chat.encrypt true`). Safe to repeat or interrupt; each chat is checked after it is written, and any that can't be converted are listed and left as they were |
| `kunji history decrypt` | Turn encrypted chats back into plain files |
| `kunji history key export` | Print the key that protects encrypted chats, for a backup. Without the key encrypted chats can't be opened |
| `kunji history key import` | Restore the key from a backup (asks for it, hidden). Won't replace a different key already in the keychain unless you add `--force` |
| `kunji history key delete` | Remove the key from the keychain (warns first) |
| `kunji history delete 3fa2c1` | Delete one chat (`--all` deletes every chat, including encrypted ones that can't be opened; those can't be deleted by id) |
| `kunji history prune --older-than 30d` | Delete chats with no new messages for 30 days. Shows how many and asks first; add `--yes` to skip the question (required in scripts and cron, where kunji can't ask) |

`--older-than` takes a whole number and a unit: `d` days, `w` weeks, `m` months (30 days),
`y` years (365 days), e.g. `7d`, `4w`, `6m`, `1y`. A chat's age is the time of its last message,
so an old chat you continued yesterday is kept. To prune automatically when you start a chat or open the
interactive menu (not on every command), set `kunji config set chat.keep_days 90` (0 = off, the default).

Chats are stored only on your computer. Stop saving with
`kunji config set chat.history false`, or skip saving for one chat with
`kunji chat --no-history`. `/save <file>` still writes the Markdown file you ask for.

## Models and providers

| `kunji compare "Explain recursion"` | Same prompt to your default model and your other providers' defaults (up to three) |
| `kunji compare "Explain recursion" -m openai:gpt-4o-mini -m groq:llama-3.3-70b-versatile` | Same prompt, several models; shows the fastest and cheapest |
| `kunji compare "Explain recursion" -m openai:gpt-4o-mini -m groq:llama-3.3-70b-versatile --json` | Same comparison as one JSON object for scripts and small evals: per model `model` (the `provider:model` that answered), `requested` (what you passed to `-m`), `ok`, `answer`, `error`, `elapsed_seconds`, `input_tokens`, `output_tokens`, `tokens_estimated`, `cost_usd` (USD, `null` when unknown), `interrupted`. No live screen. A model that fails gets `"ok": false` and an `error` (never a key); the command still exits 0 |
| `kunji models openai` | List a provider's models with prices (`--search llama` or `-q llama` filters, `--limit 100` or `-n 100` shows more than 50) |
| `kunji models openai --json` | Same list as JSON for scripts (prices in USD per 1M tokens, `null` when unknown) |
| `kunji use anthropic:claude-sonnet-4-5` | Set your default model (`kunji use` on its own shows the current one) |
| `kunji keys add groq --model llama-3.3-70b-versatile` | Add a key and set that provider's default model. `--key-stdin` reads the key from stdin, `--no-verify` skips the online check |
| `kunji keys list` | Providers with keys (keys are always masked) |
| `kunji keys list --json` | Same list as JSON for scripts: `id`, `name`, `key_source` (`keychain`, `file`, `env:NAME` or `none`), `default_model` and the masked `key` (`null` when there is none). The full key is never printed. Add `--all` to include providers without keys |
| `kunji keys test` | Check every key still works |
| `kunji keys migrate --to file` | Move your keys from the OS keychain into the encrypted file `data/keys.enc` (asks you to choose a passphrase; set `KUNJI_KEYS_PASSPHRASE` for scripts). `--to keychain` moves them back |
| `kunji keys remove groq` | Delete a key and its settings (`--yes` skips the question) |
| `kunji providers` | All supported providers, including loaded [plugins](WRITING_PLUGINS.md) (type `plugin`) |
| `kunji providers remove lmstudio` | Remove a custom server you added |
| `kunji providers add lmstudio --base-url http://localhost:1234/v1 --no-key` | Add your own OpenAI-compatible server (see [Custom providers](CUSTOM_PROVIDERS.md)). `--name "LM Studio"` sets the name shown in lists |


## Cost and budgets

| `kunji usage` | Tokens and cost per model for the last 7 days (`-d 30` for a month) |
| `kunji usage --provider groq` / `--model gpt-4o-mini` | Only the rows for that provider and/or model, with totals (including Today) for just those rows. Use both together, with `-d`, and with `--json`, `--csv` or `--by day`. Matching ignores case; an unknown provider id is an error that lists the known ones |
| `kunji usage --by day` | One row per day (requests, tokens, cost) with a ▇ bar so you can see trends. Days with no usage show 0, dates are your local dates. The bar is scaled by cost, and any day with requests gets at least one block. If no cost in the window is known, the bar is scaled by request count instead, so it shows volume, not spend. The bar and token columns hide on narrow terminals. Works with `-d 30`; not combinable with `--json` or `--csv` |
| `kunji usage --json` | Same data as JSON for scripts; costs are numeric USD (`-d 30 --json` works too) |
| `kunji usage --csv` | One row per request for spreadsheets: ISO 8601 local time, provider, model, tokens, `cost_usd`, cost in your display currency, `estimated`. Unknown prices leave the cost cells empty. Example: `kunji usage --csv -d 30 > ai-costs.csv` (not combinable with `--json`) |
| `kunji budget set openai 2` | Daily limit for one provider (warns at 80%, stops at 100%) |
| `kunji budget set all 5` | Daily limit across all providers |
| `kunji budget show` | Today's spend against each limit |
| `kunji budget show --json` | Same data as JSON for scripts and status bars: `currency` and a `budgets` list of `scope`, `limit`, `spent` (both in your display currency) and `state` (`ok`, `warn` from 80%, `block` at 100%) |
| `kunji budget clear openai` | Remove a limit |

## Settings

In the menu, **Settings** opens a full-screen form with the common settings (currency and rate, theme, saved chats and how long to keep them, system prompt, update check, price list). Move with ↑/↓ or Tab, change toggles and lists with Space or ←/→, save with Ctrl+S, cancel with Esc. Any setting can also be changed with the commands below.

| `kunji config set display.currency INR` | Show costs in rupees |
| `kunji config set display.usd_rate 84` | Your conversion rate from US dollars |
| `kunji config set fallback '["groq:llama-3.3-70b-versatile"]'` | Model to try when yours is rate-limited |
| `kunji config get display.currency` | One setting |
| `kunji config unset chat.system_prompt` | Go back to a setting's default |
| `kunji config set aliases.fast groq:llama-3.3-70b-versatile` | Define a model alias, then use it anywhere a model is accepted (`-m fast`, `/model fast`) |
| `kunji config set display.language hi` | Show the home menu in Hindi (`en` or `hi`) |
| `kunji config set display.theme light` | `dark`, `light` or `auto` |
| `kunji config show` | All settings |
| `kunji config path` | Where kunji keeps its files |
| `kunji --version --verbose` | Version plus Python and OS, for bug reports |

| `kunji version` | Version, latest version and system info |

All settings: [CONFIG.md](CONFIG.md).
