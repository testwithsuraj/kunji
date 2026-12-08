# Changelog

All notable changes are listed here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[semantic versioning](https://semver.org/).

## [Unreleased]

### Added

- **SambaNova Cloud provider.** Add it with `kunji keys add sambanova` (key from
  `SAMBANOVA_API_KEY`) and use its OpenAI-compatible models with
  `kunji chat -m sambanova:<model>`.

## [0.1.5] - 2026-12-08

### Changed
- **Better token estimates when a provider reports no usage.** The `~` token counts were a flat
  four characters per token, which was 30-75% off for JSON, Markdown, Hindi and Chinese. They now
  count letters, punctuation runs and repeats, whitespace, groups of digits, emoji and non-Latin
  scripts separately, so the estimate is within about 12% of OpenAI's cl100k_base counts on the
  English, code, JSON, Hindi, Chinese, Markdown-rule, emoji and long-number samples (the average
  error across a 23-sample corpus drops from 23% to 8%). A long rule such as `-----`, a banner
  comment, an emoji or a ten-digit number no longer throws the count off. No new dependency and no
  new network call.
- **Setup guides for LM Studio, vLLM and the llama.cpp server.** The "Custom servers" docs page
  now shows, for each of them, how to start the server, the exact `kunji providers add` command
  and how to check the connection, plus a table of the common errors (server not running, wrong
  port, address without `/v1`, rejected or missing API key) and what to do about each. The
  llama.cpp default port is `9931` in current builds, not `8080`.
- **Docs refresh.** The README, `ROADMAP.md`, `docs/COMMANDS.md` and `docs/CONFIG.md` now match
  the current commands and settings. The docs site has new guides for undo and branch, the
  settings form and the language setting, and the install page covers Homebrew, the macOS
  Gatekeeper warning and the glibc 2.35 requirement of the Linux ARM64 download. A new check,
  `python scripts/check_settings_docs.py`, fails CI when a setting in the Settings form is missing
  from the configuration docs.
- **Clearer docs.** The sidebar is grouped as Start, Use kunji, Providers, Costs & safety,
  Reference and Help, with the how-to articles and extra guides in a "Guides & articles" group
  at the bottom. Every page now opens with a one-paragraph summary and a copyable example, and
  the docs build fails if a page has no description. The theme is lighter: system fonts for
  text and code, one accent colour, no gradients, light or dark following your OS, and wide
  tables scroll on small screens. New: an [API keys](https://kunji.iamsuraj.me/docs/guides/keys/)
  page, and a section on model aliases in "Models & aliases".
- **Simpler website.** The landing page is now one screen: the pitch, install commands for
  macOS/Linux and Windows with a copy button, links to Docs and GitHub, a short terminal demo
  and three points (any provider, the cost of every answer, keys stay in your keychain). The
  footer has Docs, Changelog, GitHub, Privacy, Terms and the English/Hindi switch. The Features
  page is removed (the docs cover it), and the page now loads under 100 KB without fonts.

### Added
- **Provider plugins.** A separate package can add a provider by registering a `kunji.providers`
  entry point; `kunji.plugin_api` is the stable import surface for plugin authors
  (`API_VERSION = 1`). Plugins are off by default and nothing from one is imported until you
  allow it by name (`plugins.allow = ["example"]`; `plugins.enabled = false` turns them all
  off). A plugin that fails to load is a warning in `kunji doctor`, never a crash, and its keys
  work like any built-in provider's. Install with `uv tool install kunji --with <plugin>` or
  `pipx inject kunji <plugin>`; the standalone download can't load plugins. Docs:
  [docs/WRITING_PLUGINS.md](docs/WRITING_PLUGINS.md) and an example in
  `examples/kunji-provider-example/`.
- **`kunji providers scan` finds local model servers.** It looks on this computer only
  (`127.0.0.1`) for Ollama, LM Studio, llama.cpp, vLLM and Jan, shows how many models each one
  has, and asks whether to save each as a provider (`--yes` saves them all). Nothing is probed
  unless you run the command (first-run setup asks before it looks), and it ignores proxy
  settings.
- **Azure OpenAI.** Use your company's Azure deployments with `kunji chat -m azure:<deployment>`.
  `kunji keys add azure` asks for your resource name and checks the key; the key can also come
  from `AZURE_OPENAI_API_KEY`. kunji sends it in the `api-key` header, and streaming, usage and
  cost work as with OpenAI. Pick the API version with `providers.azure.api_version`, or set
  `providers.azure.base_url` to your `https://<resource>.openai.azure.com/openai/v1/` address.
  See the new Azure OpenAI page in the docs.
- **Amazon Bedrock.** `kunji chat -m bedrock:anthropic.claude-3-5-sonnet-20241022-v2:0` now
  streams answers, with token usage, from Bedrock's Converse API, so you can use Claude, Llama,
  Mistral and Nova models billed to your AWS account. Sign in with a Bedrock API key
  (`kunji keys add bedrock`, or `AWS_BEARER_TOKEN_BEDROCK`). The region comes from
  `providers.bedrock.region` or `AWS_REGION` and defaults to `us-east-1`. Signing in with
  your normal AWS credentials is not supported yet.
- **Google Vertex AI provider.** Use Gemini and partner models on Google Cloud with
  `kunji chat -m vertex:gemini-2.5-flash`. There is no API key: kunji signs in with your
  `gcloud` login (`gcloud auth print-access-token`) or with a service account JSON file
  (`providers.vertex.credentials` or `GOOGLE_APPLICATION_CREDENTIALS`), and renews the
  short-lived token itself. Set the project and region with
  `kunji config set providers.vertex.project <id>` and `providers.vertex.location` (default
  `us-central1`; `GOOGLE_CLOUD_PROJECT` and `GOOGLE_CLOUD_LOCATION` also work). `kunji doctor`
  says which credential source it will use, without showing a path or token. Tokens stay in
  memory. Vertex has no model list endpoint here, so `kunji models vertex` shows a fixed set of
  Gemini ids; any other model id still works.
- **`--max-cost` caps what one run can spend.** `kunji chat`, `ask` and `compare` accept
  `--max-cost 0.50` (in your display currency). Before each turn kunji estimates the input cost
  and refuses to send it if the run would pass the limit. While an answer streams, kunji stops
  the request once the running cost passes the limit, keeps the partial answer and says why.
  When the cap is hit, the command exits with code 3 so scripts can tell. Prices come from your
  `[pricing]` overrides, the kunji catalog or OpenRouter; a model with no known price is refused
  because its cost cannot be limited. `compare --json` adds a `capped` field per model.
- **Encrypted key file for systems without a keychain.** `kunji keys migrate --to file` keeps
  your API keys in `data/keys.enc`, encrypted with a passphrase you choose (asked once per
  session, or taken from `KUNJI_KEYS_PASSPHRASE` for scripts; never stored). The file is private
  to you, and a wrong passphrase gives a clear error without touching it. `--to keychain` moves
  keys back, and `kunji doctor` suggests the file when no keychain is found. Limits are
  explained in `docs/PRIVACY.md`.
- **`kunji ask --json-schema schema.json` and `--json`.** Get a JSON answer for scripts: only the
  JSON is printed, so it pipes into `jq`. The schema is sent the way each provider expects
  (`response_format` for OpenAI-compatible providers including Gemini, a forced tool call for
  Anthropic) and the answer is checked locally. An invalid answer is sent back once with the
  error, then kunji exits 4. `--json` accepts any JSON object. Providers or models that cannot
  do structured output give a clear error. Adds the `jsonschema` dependency.
- **Reasoning effort and visible thinking.** `chat.reasoning` (`off`, `low`, `medium`, `high`) and
  `/think <level>` in chat set how hard a reasoning model thinks: Anthropic gets a
  `thinking.budget_tokens` (and a larger `max_tokens`, as the API requires), OpenAI-compatible
  providers get `reasoning_effort`. While the model thinks, a dim lane shows the last three lines
  of its reasoning, then it collapses to `Thought for 12.0s · 1.8k tokens`. `/thoughts` prints
  the full reasoning of the last answer. Reasoning is not saved to history unless
  `chat.save_thinking` is `true`. Works from 40 to 200 columns; English and Hindi text.
- **Anthropic prompt caching.** Claude requests now mark the system prompt and the last earlier
  message with `cache_control: {"type": "ephemeral"}`, so long chats pay the cheaper cached rate
  for the repeated part. The line under each answer shows it, for example
  `12,400 in (9,800 cached) · saved $0.03`. Turn it off with
  `kunji config set providers.anthropic.prompt_cache false`.
- **Secret warning before sending.** Messages and attached files are checked offline for likely
  secrets (`sk-`, `sk-ant-`, `ghp_`, `github_pat_`, `AKIA`, `xoxb-`/`xoxp-`, `AIza`, private-key
  blocks, JWTs and your own stored provider keys). Chat shows where, masked, and asks **Redact and
  send**, **Send anyway** or **Cancel**. `kunji ask` refuses with exit code 2 unless
  `--allow-secrets`. Detected values are masked on screen and removed from saved chats. Turn it off
  with `security.secret_scan = false`.
- **Saved prompts as system prompts.** `/system @reviewer` in a chat, or `-s @reviewer` with
  `kunji chat` and `kunji ask`, uses the saved prompt `reviewer` as the system prompt. Tab
  completes the names after `/system @`, and `/system` on its own shows which `@name` is in use.
  Prompts that contain `{input}` or `{git_diff}` are refused with a short message, since they
  expect text or a diff to be filled in.
- **Clearer error screens.** Provider, network and budget errors in chat, `kunji ask`,
  `kunji compare` and `kunji keys test` now show one card: what happened, why, a **Try** line
  with the exact command to run next (for example `kunji keys add openai`, `/model openai:...`
  or `kunji config set network.timeout 360`), and the provider's own message as dimmed
  details with keys masked. Covered cases: key rejected, model not found (with close matches),
  rate limit (with the wait time), out of credits, timeouts, DNS and proxy problems, conversation
  too long, provider outages and the daily budget limit.
- **Plain mode for screen readers.** `kunji --plain`, `display.plain = true` or a `TERM=dumb`
  terminal turns off boxes and live views. Answers print once, when they are finished. Statuses
  are full sentences such as "Finished: Verifying key. Took 1.2s.", and tables, cards and forms
  become `label: value` lines that show every column at any width. `FORCE_COLOR` keeps
  colour on in pipes and CI, and `NO_COLOR` still turns it off. A test checks that both themes meet the
  WCAG AA text contrast of 4.5:1. It has not been tried with NVDA or Orca yet.
- **Code blocks you can read and copy.** Code in answers is now highlighted in a theme that
  follows `display.theme`, under a small header such as `python · 12 lines · [1]`. Blocks over 15
  lines get line numbers on terminals 60 columns or wider, and long lines wrap instead of running
  off the screen (40 to 200 columns). `/copy code` copies the last code block, `/copy code 2` a
  specific one by its `[n]`, and `/copy all` the whole answer. Plain `/copy` works as before.
  While an answer streams, only the block still being written is redrawn.
- **Command palette in chat (Ctrl+K).** Press Ctrl+K to search slash commands, saved `@prompts`,
  models, aliases and recent chats in one list, with a short description and the keyboard
  shortcut for each. Letters only need to appear in order, so `mdl` finds `/model`. Enter runs
  the item, or puts it in the input when it needs more from you (like `/file` or a prompt). Esc
  closes it. It opens instantly even with hundreds of models. In a terminal that cannot draw it
  (piped input, `TERM=dumb`) Ctrl+K does nothing and `/help` still works.
- **A proper changelog page.** https://kunji.iamsuraj.me/changelog/ shows one card per release
  with the date, a short summary and coloured Added / Changed / Fixed / Security groups, a
  link to each version (for example `/changelog/#0.1.4`) and a "Compare on GitHub" link.
  "Unreleased" is at the top and marked as not released. Follow it with the feed at
  `/changelog/feed.xml`. The site footer and docs sidebar now point to it, and `kunji upgrade`,
  the update notice and the end-of-chat message link to the page for the new version. This file
  is still the only source, and CI now checks that it is valid Keep a Changelog.
- **Signed releases.** The release workflow now makes build provenance attestations for every
  release file (binaries, sdist, wheel, installers and `SHA256SUMS.txt`), signs `SHA256SUMS.txt`
  with cosign (keyless, `SHA256SUMS.txt.sigstore.json`) and publishes to PyPI with PEP 740
  attestations. Check a download with `gh attestation verify kunji-linux-x64 --repo
  testwithsuraj/kunji --signer-workflow testwithsuraj/kunji/.github/workflows/release.yml`; see
  `SECURITY.md`. Also fixes a duplicate `needs` key that made
  `release.yml` invalid.
- **Dependency vulnerability scanning and an SBOM.** CI now runs `pip-audit` and fails when a
  dependency has a known vulnerability with a fixed version. Each release includes a CycloneDX
  SBOM (`kunji-<version>.cdx.json`) that lists kunji's runtime dependencies as resolved on Linux
  x64 (other platforms' binaries may differ), and
  `SECURITY.md` says how quickly binaries are rebuilt for dependency fixes.
- **Tool-calling groundwork (provider layer).** Both provider kinds can now send tool
  definitions and tool results and stream back complete tool calls. Nothing uses it yet and
  requests without tools are unchanged. Part of #61.
- **Project instructions.** `kunji chat` and `kunji ask` add a `KUNJI.md` (or `AGENTS.md`) from the
  current folder or a parent, up to the git root, to the system prompt (32 KB at most). The chat
  header shows `using KUNJI.md (1.2k tokens)` and `/context` prints what was loaded. Turn it off
  with `--no-project` or `chat.project_file = false`.
- **Shell mode: `kunji do "…"`.** Describe what you want ("find files over 100 MB in my home
  folder") and kunji asks your model for one command for your shell and OS. You see the command,
  what it does and a risk label (read-only, changes files, needs admin, network, destructive),
  then choose Run, Edit or Cancel. The default is Cancel, and nothing runs until you pick Run:
  there is no `--yes` and no setting that skips the question. Kunji also checks the command
  itself, so a model that calls `rm -rf ~` "read-only" still shows as destructive. Dangerous
  commands ask you to type `run` as a second step. The command's output appears live and kunji
  exits with its exit code. `--dry-run` shows the command without offering to run it, `--shell`
  picks the shell, and the menu has a "Run a command from a description" entry. Your API keys
  are removed from the environment the command sees. A command with control characters, zero-width characters (joiners used in Indic text and emoji are allowed) or
  hidden text direction marks is refused, and a command kunji does not recognise is shown as
  "not recognised" instead of read-only. See [docs/shell-mode.md](docs/shell-mode.md).
- **Optional encryption of saved chats.** `kunji config set chat.encrypt true` saves new chats
  encrypted (AES-256-GCM) with a random key kept in your OS keychain, so someone who copies your
  data folder can't read them. It is off by default. Where there is no keychain, set
  `KUNJI_CHAT_KEY`. `kunji history encrypt` and `kunji history decrypt` convert the chats you
  already have, safely and in either direction. `kunji history key export`, `import` and `delete`
  back up and restore the key: without it encrypted chats can't be opened, and `kunji history`
  tells you how many are waiting instead of hiding them. Titles, prompts and answers are
  protected; the chat id, last-used time and size are not, and `history export`, input history
  (↑) and old plain copies stay plain. Search keeps working, but while encryption is on it reads
  each chat instead of using the search index, which is deleted when you turn encryption on.
- **Linux ARM64 single-file download.** Releases include `kunji-linux-arm64` for Raspberry Pi
  4/5 and ARM servers, listed in `SHA256SUMS.txt`. It needs glibc 2.35 or newer (Debian 12,
  Ubuntu 22.04 and later).
- **macOS single-file download.** Releases include `kunji-macos-arm64` for Apple silicon Macs,
  listed in `SHA256SUMS.txt`. It is not signed yet, so the install docs explain how to get past
  Gatekeeper (right-click, Open, or `xattr -d com.apple.quarantine`). If GitHub has no Mac
  machine free at release time, the release is published without it.
- **Faster `kunji history search`.** Search now uses a SQLite full-text index (built into
  Python) kept in the cache folder, so it stays quick with thousands of saved chats. Results
  come best match first, with the match highlighted. The chat files remain the source of truth:
  the index is rebuilt when missing or out of date, and `kunji history reindex` rebuilds it on
  demand. Searches shorter than 3 characters, and computers whose SQLite lacks FTS5, read every
  chat as before.
- **Live race lanes in `kunji compare`.** Each model gets one row: a spinner while waiting, a bar
  and a growing token count while streaming (relative to the longest answer so far), then the
  time with a "fastest" badge for the quickest model, or a short reason if it failed. Rows fit
  from 40 to 200 columns (two lines per model below 64).
- **Full-screen Settings form.** Choosing Settings in the menu now opens one screen with every
  setting: ↑/↓ or Tab to move, Space to toggle or change a list (currency, theme), text fields
  that show an error as you type, and Save / Cancel (Ctrl+S / Esc). It works from 40 to 200
  columns and follows the colour theme. Where a full-screen form can't run (no terminal, a
  "dumb" terminal, or smaller than 40x12) the old question-by-question menu is used. API keys
  are not part of this form. `kunji config show` and `kunji config path` still list and locate
  everything.
- **`/undo` and `/branch` in chat.** `/undo` removes your last question and its answer (repeat it
  to go back further) and updates the saved chat. Tokens and cost already spent are not refunded,
  so `/cost` and your usage history do not change. `/branch` saves the conversation so far as a
  new chat and continues in it, keeping the original; it is not available in `--no-history`
  chats or when `chat.history` is off. `kunji history show <id>` says which chat a branch came
  from. Saved chats get optional `parent_id` and `branch_at` fields; older chat files load as
  before.
- **"Thinking…" shimmers while you wait.** A soft light band moves across the word using
  three greys from the theme, about one pass every two seconds, drawn on the existing refresh.
  It is off when `NO_COLOR` is set, when output is not a terminal, and with the new
  `display.motion = false` setting (default `true`).
- **Budget bar in the chat toolbar.** With a daily budget set, the toolbar shows
  `▰▰▰▱▱▱▱▱▱▱ 19% of $2.00` instead of `today $0.38 / $2.00`. The bar is green below 80%, orange
  from 80% and red at 100% (past 100% it stays full and the number keeps counting, e.g. `120%`).
  With both a provider and an `all` budget, the one that is closer to its limit is shown. On
  narrow terminals it shrinks to `today $0.38 / $2.00`, then to just the percentage, and
  `/help` goes first. With `NO_COLOR` set the toolbar keeps the plain text.
- **Ctrl+R searches your earlier messages.** Press `Ctrl+R` in a chat, type part of a message you
  sent before and press Enter to put it back in the input (Enter again sends it). Multi-line
  messages come back whole. Searching also works in a `--no-history` chat, over that chat's
  messages only. Enter used to do nothing while a search was open; it now accepts the match.
- **Model aliases.** Give a model a short name in `[aliases]` (for example
  `fast = "groq:llama-3.3-70b-versatile"`) and use it anywhere a `provider:model` works:
  `-m fast`, `/model smart`, `kunji use fast`, `kunji compare -m fast -m smart`, `default_model`
  and `fallback`. Set one with `kunji config set aliases.fast groq:llama-3.3-70b-versatile`.
  A provider id beats an alias of the same name, and an alias cannot point to another alias.
  Chat tab completion lists your aliases. See `docs/CONFIG.md`.
- **Share saved prompts.** `kunji prompts export standup review-pr > my-prompts.toml` writes
  your prompts as TOML (no names: all of yours), and `kunji prompts import my-prompts.toml`
  adds them on another machine. Import checks every prompt first and imports nothing if one is
  invalid, shows what it will add or replace, and asks before replacing (`--yes` skips the
  question). Files only, there is no import from a URL.
- **`/retry` with another model.** `/retry openai:gpt-4o` asks your last question again with
  that model for this one answer, then goes back to your current model. The answer line and the
  cost show the model that answered. An unknown model or a missing key is reported and your
  chat is left as it was. This one-off request does not use your fallback models. Tab completes
  the model name.
- **`/edit` in chat.** Opens your last message in your editor (`$VISUAL`, then `$EDITOR`, then
  `notepad` on Windows or `nano`/`vi` elsewhere; arguments such as `code --wait` work). When you
  save and close, the last question and its answer are replaced and the edited message is sent.
  If you leave the file unchanged or empty, nothing happens.
- **Cerebras provider.** Add it with `kunji keys add cerebras` (key from `CEREBRAS_API_KEY` or
  the Cerebras Cloud console). It uses Cerebras's OpenAI-compatible API. Prices for Cerebras
  models are not taken from OpenRouter's list, so costs show as unknown until you set them under
  `[pricing."cerebras:<model>"]`.
- `/tokens` in a chat shows roughly how many tokens the next message will send (conversation,
  system prompt and attached files), what that input costs at the model's price, and how much of
  the model's context window it uses when that is known.
- `kunji compare --json` prints one JSON object with each model's answer, time, tokens, cost
  and any error (`model` is the resolved `provider:model`, `requested` is what you passed),
  with no live screen, so compare works in benchmark and eval scripts. A model
  that fails shows `"ok": false` and an `error` (API keys are removed); the exit code stays 0.
- `@docstring` saved prompt: `kunji @docstring -f utils.py` returns your code with docstrings and
  comments added in the language's usual style, with the logic left untouched.
- Website: added `apple-touch-icon.png` (180x180) and `favicon-32.png`, so saving the site to a phone
  home screen shows the key logo instead of a blank tile.
- **Light theme.** `display.theme = "light"` (or Settings, Colour theme) switches every colour to a
  palette that is readable on a white background: chat, toolbar, menus, tables, code blocks and
  `kunji config show`. `"auto"` reads `COLORFGBG` and falls back to dark. The default stays `"dark"`.
- **`kunji compare` shows answers side by side on wide terminals.** At 140 columns or more, 2 or 3
  answers sit next to each other, each in its own frame with its time, tokens and cost under it. With
  4 or more answers they wrap into rows of up to 3. Narrower terminals keep the stacked layout.
  The side-by-side layout uses the terminal width and ignores `display.max_width`.
- **Pending files show in the chat toolbar.** After `/file app.py` the bottom toolbar reads
  `📎 1 file` (or `📎 2 files`) until the next message sends them. On narrow terminals `/help` and
  then today's spend are dropped first, so the model and the file count stay visible. A model name that still does not fit is shortened
  in the middle (`groq:llama-3…b-versatile`).
- **Answer details in saved chats.** Each answer in a saved chat now keeps the model that wrote
  it, its input and output tokens, its cost and how long it took. `kunji history show` and
  `kunji history export` print them as a small line under the answer, so you can tell answers
  apart after a `/model` switch. Cost follows `display.currency`, and shows "cost unknown" when
  the price is not known. Chats saved by earlier versions still open and show no line. The
  details stay on your computer and are never sent to a provider when you resume a chat.
- More currency symbols for `display.currency`: BRL (`R$`), CNY (`CN¥`), KRW (`₩`), IDR (`Rp`),
  AUD (`A$`), CAD (`C$`), CHF, SGD (`S$`), AED, PKR (`Rs`), BDT (`৳`), NGN (`₦`), TRY (`₺`) and
  RUB (`₽`). CHF, AED, `Rp` and `Rs` are followed by a space (`CHF 2.00`). Other codes still show
  as `SEK 2.00`. JPY, KRW and IDR now show amounts of 1 or more without decimals (`¥300`).
- Troubleshooting page: what to do when kunji finds no OS keychain (environment variables,
  making them permanent, checking with `kunji doctor`).
- **`@grammar` saved prompt.** `kunji @grammar "their going to the market tomorow"` returns the
  text with spelling and grammar fixed, keeping your meaning and tone, and nothing else. It is
  listed by `kunji prompts`.
- `kunji --version --verbose` also prints the Python version and OS, for bug reports. Plain
  `kunji --version` is unchanged. The bug report template asks for it.
- **Proxy support.** `network.proxy` sends kunji's own requests (providers, price lists, update
  check) through an HTTP or HTTPS proxy, for example
  `kunji config set network.proxy http://proxy.example.com:8080`. It does not apply to
  `kunji upgrade`, whose installer reads the environment variables. Without the setting, the
  standard `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` and `NO_PROXY` variables work, now documented
  and tested. With the setting, loopback addresses (`localhost`, `127.0.0.0/8`, `::1`, `0.0.0.0`)
  and `NO_PROXY` hosts (names, IPs, CIDR ranges) go direct; with only environment variables, list
  them in `NO_PROXY` yourself. The setting cannot hold a password (config.toml is plain text): a
  proxy that needs one goes in `HTTPS_PROXY` (for `https://` addresses), `HTTP_PROXY` (for
  `http://` ones) or `ALL_PROXY` (both). An unusable `network.proxy` now prints a warning once per
  run. `kunji doctor` shows the proxy used for HTTPS
  requests and where it came from, with passwords hidden (`user:****@host`), as do
  `kunji config get/show` and error messages.
- **Fireworks AI provider.** Add it with `kunji keys add fireworks` (key from `FIREWORKS_API_KEY`
  or the Fireworks dashboard). It uses Fireworks' OpenAI-compatible API. Model names look like
  `accounts/fireworks/models/<model>`, for example
  `kunji chat -m fireworks:accounts/fireworks/models/glm-5p3-flash`. Prices for Fireworks models are
  not taken from OpenRouter's list, so costs show as unknown until you set them under
  `[pricing."fireworks:<model>"]`.
- **Eight more providers.** Add each with `kunji keys add <id>`, or set its key variable, and list
  its models with `kunji models <id>`. All use OpenAI-compatible APIs:
  `moonshot` (Moonshot AI Kimi, `MOONSHOT_API_KEY`), `qwen` (Alibaba Qwen through DashScope's
  international endpoint, `DASHSCOPE_API_KEY`), `zai` (Z.ai GLM, `ZAI_API_KEY`), `minimax`
  (`MINIMAX_API_KEY`), `cohere` (`COHERE_API_KEY`), `nvidia` (NVIDIA NIM at build.nvidia.com,
  `NVIDIA_API_KEY`), `nebius` (Nebius Token Factory, `NEBIUS_API_KEY`) and `vercel` (Vercel AI
  Gateway, `AI_GATEWAY_API_KEY`). Prices for these models are not taken from OpenRouter's list, so
  costs show as unknown until you set them under `[pricing."<id>:<model>"]`.
- **Hugging Face provider.** Add it with `kunji keys add huggingface` (key from `HF_TOKEN` or a
  token from huggingface.co/settings/tokens; a read token is enough). It uses Hugging Face
  Inference Providers' OpenAI-compatible router (`https://router.huggingface.co/v1`), and
  `kunji models huggingface` lists the models it serves. Model ids look like
  `deepseek-ai/DeepSeek-R1`, and you can add `:fastest`, `:cheapest` or a provider name to choose
  how a request is routed, for example `kunji chat -m huggingface:deepseek-ai/DeepSeek-R1:fastest`.
  Prices for Hugging Face models are not taken from OpenRouter's list, so costs show as unknown
  until you set them under `[pricing."huggingface:<model>"]`.
- **Perplexity provider.** Add it with `kunji keys add perplexity` (key from `PERPLEXITY_API_KEY`
  or the Perplexity API console). It uses Perplexity's OpenAI-compatible Orchestrator API
  (`https://api.perplexity.ai/orchestrator/v1`), and `kunji models perplexity` lists the models
  your account can call. Model ids carry a vendor prefix, such as `perplexity/glm-5.3`. Prices for
  Perplexity models are not taken from OpenRouter's list, so costs show as unknown until you set
  them under `[pricing."perplexity:<model>"]`.
- **DeepInfra provider.** Add it with `kunji keys add deepinfra` (key from `DEEPINFRA_API_KEY`
  or the DeepInfra dashboard). It uses DeepInfra's OpenAI-compatible API. Prices for DeepInfra models are not taken from
  OpenRouter's list, so costs show as unknown until you set them under
  `[pricing."deepinfra:<model>"]`.
- **`kunji history prune --older-than 30d`** deletes saved chats with no new messages for that
  long (units `d`, `w`, `m` = 30 days, `y` = 365 days). It shows how many chats match and asks
  first; `--yes` skips the question. The optional setting `chat.keep_days` (off by default)
  does the same without prompting when a chat or the menu starts.
- `kunji chat` warns once when a conversation reaches 75% of the model's context window, before
  the provider returns an error: `! This chat is ~150k tokens; claude-sonnet-4-5's limit is
  ~200k. /new starts fresh.` It uses the last answer's real input size and falls back to an
  estimate. Window sizes come from OpenRouter's list (cached with the prices; no extra request),
  or set your own with `[context_limits] "provider:model" = 200000`. No known size, no warning.
  `/new` resets it.
- **Configurable request timeouts.** `network.timeout` (default 180 s) sets how long kunji waits
  for a provider's reply, so slow local models such as a big Ollama model can finish, or a short value
  can make kunji fail fast. `network.connect_timeout` (default 10 s) sets the connection wait.
  When a request times out, the error tells you which setting to raise. Example:
  `kunji config set network.timeout 600`.
- Costs now account for cached input. kunji reads cached token counts from OpenAI-style and
  Anthropic answers, and reasoning token counts from OpenAI-style answers (Anthropic does not
  report them), and prices cached input at the model's cached rate when one is known (from
  OpenRouter's list or your own `cache_read` / `cache_write` in `[pricing."provider:model"]`).
  Without a known cached price, that input is priced at the normal rate, which over-states
  cache reads but can under-state cache writes that cost more than normal input. Anthropic's
  cached tokens, which were left out of the input count, are now included. The usage log gains
  optional `cached_in`, `cache_write_in` and `reasoning_out` fields; old logs still work.
- `kunji usage --by day` shows one row per day with requests, tokens, cost and a small bar, so
  you can see spending trends. Days with no usage show 0 so gaps are visible. Example:
  `kunji usage --by day -d 30`.
- **Chat waits out short rate limits.** On a 429 with a `Retry-After` of up to
  `network.max_retry_wait` seconds (default 10, 0 = never wait or retry), `kunji chat` shows a countdown
  and retries the same model once before using your fallback. A `Retry-After` of 0 retries at once. Ctrl+C skips the wait.
- `kunji chat --no-history` starts a chat that is not saved, without changing `chat.history`.
  It also keeps your typed prompts out of the saved ↑ input history: ↑ recalls them only until the chat ends. The chat header says so.
- `kunji usage --csv` writes one row per request (time, provider, model, tokens, cost in USD and
  in your display currency, estimated) so you can open it in Excel or LibreOffice.
  Example: `kunji usage --csv -d 30 > ai-costs.csv`.

### Security
- **Release provenance as a file, and a hardened build.** Each GitHub release now also carries
  `kunji-X.Y.Z.intoto.jsonl`, the signed build provenance, so `gh attestation verify --bundle`
  works without the GitHub API (see `SECURITY.md`). Every CI and release workflow now installs its
  tools and dependencies from hash-pinned lock files in `requirements/`, workflow tokens get write
  access only in the job that needs it, CodeQL also scans pull requests, and two Atheris fuzz
  targets (`fuzz/`) check key redaction and the SSE stream parser. Installing kunji is unchanged.
- **Hardened GitHub Actions workflows.** Every action is pinned to a full commit SHA, the
  Pages deploy permissions are limited to the deploy job, an OpenSSF Scorecard workflow and
  badge were added, and `zizmor` now checks workflow changes in CI.

### Fixed
- **`kunji do` no longer ships untranslated.** The shell-mode screens added in #209 used
  `do.*` messages that were never added to `locales/en.py` or `locales/hi.py`, so
  `python scripts/check_i18n.py` reported 29 missing keys and the i18n and shell tests failed
  on `main`. English and Hindi text added for each.
- API keys are now also hidden from error messages when a provider echoes them back
  URL-encoded or split over two lines. A new leak-canary test suite checks that keys never reach
  the terminal, files under `KUNJI_HOME`, or any host other than their own provider.
- `/edit` no longer loses or blocks edits. Stopping the resent message before any answer arrives
  now brings back your previous question and answer (they were left in the saved chat while the
  edited question stayed on screen), and the edit is kept for `/edit`. A problem creating the
  draft file, or Ctrl+C while the editor is open, now shows an error or "Edit cancelled." and
  stays in the chat instead of ending it. After a failed resend, saving the kept draft without
  changes now sends it.
- `/retry` no longer loses your question and the previous answer when the new request fails (a
  rejected model, a network error) or is stopped by the daily budget. Your chat stays as it was.
- Streamed answers no longer break when the text contains a Unicode line separator (such as U+2028
  or U+0085). The stream reader cut the reply at that character and the rest was lost or garbled.
- A blank model (for example `kunji ask -m " "`) now uses your default model, like leaving `-m`
  out. It used to fail with "No model selected yet." even when a default was set.
- Long answers stream smoothly. While an answer was arriving, kunji redrew the whole answer about
  12 times a second, so a 5,000-word reply made the terminal stutter, most on Windows. It now
  draws only the part still being written, and keeps what is finished. The answer printed at the
  end is unchanged. `scripts/bench_stream.py` measures it.
- `kunji providers add` no longer accepts a provider id that ends in a newline, such as
  `"proxy\n"`. The check let it through, so the id could end up in your config.
- Relative times in `kunji keys list` no longer crash on a timestamp without a time zone, such
  as an `added` setting in a hand-edited `config.toml`. They show `—`, like any other invalid timestamp.
- `kunji upgrade` and `kunji upgrade --check` now look for a new version even when
  `updates.check` is `false`. Before, they said "You're on the latest version" without checking.
  The setting still turns off the daily background check and the update notice.
- `kunji config set context_limits.openai:gpt-4.1 100000` now takes effect. The model name's
  dot split the setting into the wrong place, so the override was saved but ignored. Dotted
  model names also work with `config get` and `config unset`, and in
  `kunji config set pricing.openai:gpt-4.1.input 2`.
- **Installer: kunji failed to start with "Could not find platform independent libraries"
  on some Windows PCs.** The installer could build kunji on a Python already on the computer;
  if that Python was broken, kunji crashed. It now always uses uv's own Python 3.12.
- Installer: an older `kunji` from `pip install kunji` could run instead of the new one. The
  installer now puts its copy first on the user PATH, replaces a stray copy in its own folder
  and lists any other copies with the command to delete them.

## [0.1.4] - 2026-11-15

### Changed
- The installer shows three short steps with a progress spinner and timer instead of a long
  list of packages. uv's full output is shown only if something goes wrong.
- Docs and website: install with the one-line installer everywhere (install page,
  troubleshooting, FAQ, how-to guides, home page with macOS/Linux and Windows tabs).

### Fixed
- The docs at https://kunji.iamsuraj.me/docs/ showed without styles or logo: they were
  still built for the old testwithsuraj.github.io/kunji/ address.

## [0.1.3] - 2026-11-15

### Added
- **One-line installer, no Python needed.** macOS/Linux:
  `curl -fsSL https://kunji.iamsuraj.me/install.sh | sh`,
  Windows: `irm https://kunji.iamsuraj.me/install.ps1 | iex`.
  It installs kunji with [uv](https://docs.astral.sh/uv/) (and Python, if needed) and puts
  `kunji` on your PATH, so it works in any folder — no more "kunji is not recognized".
- Documentation site at https://testwithsuraj.github.io/kunji/docs/ with guides, provider
  setup pages, a full command reference generated from the code, troubleshooting and FAQ.
- New website: interactive terminal demos (chat, switch model, compare, @commit, budget),
  a Features page, light/dark theme (shared with the docs), Hindi pages and a mobile menu.
- Demo GIF and videos in the README, recorded from the real CLI (`scripts/demo/`).
- How-to guides in the docs: Claude in the terminal, a free AI CLI for Windows, the Groq API
  from the command line, ChatGPT API vs Plus cost, and AI commit messages.

### Fixed
- `kunji upgrade` now upgrades with uv when kunji was installed by the installer (pip isn't
  there in that case).
- The end of a chat said "1 replies"; it now says "1 reply".

## [0.1.2] - 2026-11-04

First release with these features (0.1.1 was built but never published).

### Added
- **A menu, so you don't have to remember commands.** Run `kunji` and pick what you want
  with the arrow keys: chat, saved chats, prompts, compare, models, providers, usage,
  budgets and settings. It stays open until you choose Exit, and leaving a chat brings you
  back to it. First time? It starts by helping you add a provider.
- **Saved prompts.** Ready-made instructions you run in one word:
  `kunji @commit` writes a commit message from your staged git changes, and `@explain`,
  `@review`, `@fix`, `@summarize` and `@translate` are built in. Use them inside a chat too
  (`@explain this error …`), or create your own with `kunji prompts add`.
- **Chats you can come back to.** Every chat is saved on your computer.
  `kunji chat -c` continues the last one, `kunji history` lists them all, and
  `kunji history search` finds old answers.
- **Attach files.** `/file app.py` in a chat (Tab completes the path), or
  `kunji ask -f app.py "what does this do?"`. Text files up to 200 KB each.
- **Upgrade notices and `kunji upgrade`.** When a new version is out, kunji tells you at
  startup and upgrades itself with one command.
- **Website** at https://testwithsuraj.github.io/kunji/ with install steps, privacy policy
  and terms.

### Changed
- Install instructions use `pip install kunji` everywhere.
- Saved-chat titles use what you typed, not the expanded prompt.

## [0.1.0] - 2026-11-02

### Added
- Interactive chat with streaming markdown answers, slash commands and history.
- Providers: OpenAI, Anthropic, Gemini, Groq, OpenRouter, DeepSeek, Mistral, xAI, Together,
  Ollama, and custom OpenAI-compatible servers.
- `/model` switching mid-conversation with tab completion.
- API keys in the OS keychain (or environment variables), verified before saving.
- Live cost meter, `kunji usage`, and daily budgets (warn at 80%, block at 100%).
- `kunji compare` — one prompt, several models, with fastest/cheapest summary.
- Automatic fallback to the next model on rate limits or outages.
- `kunji ask` with pipe support and `--raw` output for scripts.
- `kunji doctor`, `kunji models`, `kunji providers`, `kunji config`.
- Responsive, minimal theme that adapts to any terminal width.
- Update notice via PyPI and signed (Ed25519) cloud check-in client (off until a server URL
  is configured).
- Standalone downloads for Windows (`kunji-windows-x64.exe`) and Linux; macOS users install
  with `pipx install kunji` (a macOS download can be switched on later).
- Releases run automatically when the version number changes, with notes taken from this
  changelog.

### Changed
- Compact one-row summary tables (`Strip`) for the chat header, `/cost`, `keys add`,
  `usage` totals and `version` — 5 lines instead of ~11, more room for the conversation.
- `kunji compare` summary is now a table: time, tokens, cost and fastest/cheapest badges
  for every model.
- README badges restyled for readability on light and dark GitHub themes.

[Unreleased]: https://github.com/testwithsuraj/kunji/compare/v0.1.5...HEAD
[0.1.5]: https://github.com/testwithsuraj/kunji/compare/v0.1.4...v0.1.5
