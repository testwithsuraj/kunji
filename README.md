<div align="center">

# kunji (कुंजी)

**Every AI model in one terminal, with your own keys. See what every answer costs.**

```bash
curl -fsSL https://kunji.iamsuraj.me/install.sh | sh
```

Windows: `irm https://kunji.iamsuraj.me/install.ps1 | iex`

[![PyPI](https://img.shields.io/pypi/v/kunji?style=flat-square&labelColor=1f2328&color=2563eb)](https://pypi.org/project/kunji/)
[![Downloads](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Ftestwithsuraj%2Fkunji%2Fstats%2Fdownloads.json&style=flat-square&label=downloads&labelColor=1f2328&color=2563eb)](https://pypistats.org/packages/kunji)
[![CI](https://img.shields.io/github/actions/workflow/status/testwithsuraj/kunji/ci.yml?branch=main&style=flat-square&label=CI&labelColor=1f2328&color=2563eb)](https://github.com/testwithsuraj/kunji/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://img.shields.io/ossf-scorecard/github.com/testwithsuraj/kunji?style=flat-square&label=OpenSSF%20Scorecard&labelColor=1f2328&color=2563eb)](https://scorecard.dev/viewer/?uri=github.com/testwithsuraj/kunji)
[![License](https://img.shields.io/badge/license-Apache--2.0-2563eb?style=flat-square&labelColor=1f2328)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.11%2B-2563eb?style=flat-square&labelColor=1f2328&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![Providers](https://img.shields.io/badge/providers-10%2B-2563eb?style=flat-square&labelColor=1f2328)](#providers)
[![Platforms](https://img.shields.io/badge/windows%20%7C%20macos%20%7C%20linux-2563eb?style=flat-square&labelColor=1f2328&label=runs%20on)](#install)

<!-- Demo GIF hidden for now. Remove this comment wrapper to show it again.
<img src="https://raw.githubusercontent.com/testwithsuraj/kunji/main/assets/demo.gif" alt="kunji demo: the menu, a chat with Claude, switching to Groq mid-conversation with /model, and /cost" width="860">
-->

[Website](https://kunji.iamsuraj.me/) · [Documentation](https://kunji.iamsuraj.me/docs/) · [Install](#install) · [Commands](#commands) · *Kunji (कुंजी) means "key" in Hindi.*

</div>

Kunji is a terminal app for chatting with any AI model using **your own API keys**.
You pay each provider directly. Kunji never sees your bill, your keys or your prompts.

## Why kunji

- **One tool, every provider.** OpenAI, Anthropic, Google Gemini, Groq, OpenRouter,
  DeepSeek, Mistral, xAI, Together, DeepInfra, Perplexity, Cerebras, Fireworks AI, Hugging Face, Moonshot AI (Kimi), Alibaba Qwen, Z.ai (GLM), MiniMax, Cohere, NVIDIA NIM, Nebius Token Factory, Vercel AI Gateway, Azure OpenAI, Ollama (local), plus any OpenAI-compatible
  server.
- **Switch models mid-conversation** with `/model` — the conversation carries over.
- **Live cost meter.** Every reply shows tokens and cost. `/cost` and `kunji usage`
  show totals, in your currency.
- **Daily budgets.** Warns at 80%, blocks at 100%, per provider or overall.
- **Compare mode.** One prompt, several models, side by side — fastest and cheapest highlighted.
- **Model aliases.** `fast`, `smart` or any name you define for a `provider:model`, usable in `-m`,
  `/model` and `fallback`.
- **Automatic fallback.** Rate-limited or down? Kunji retries on your next model.
- **Keys in your OS keychain** (Windows Credential Manager, macOS Keychain, Secret Service),
  never in a plain-text file.
- **Shell mode.** `kunji do "find files over 100 MB"` proposes one command for your shell,
  flags risky parts, and runs it only after you choose Run.
- **Pipes.** `npm test 2>&1 | kunji ask "why is this failing?"`
- **Saved prompts.** `kunji @commit` writes a commit message from your staged changes;
  `@explain`, `@review`, `@fix`, `@summarize`, `@translate`, `@grammar`, `@tests`, `@docstring` — or make your own.
- **Chat history.** Every chat is saved on your computer. Continue with `kunji chat -c`,
  search with `kunji history search`.
- **Attach files and images.** `/file app.py` in chat, or `kunji ask -f app.py "what does this do?"`. Screenshots work too with vision models: `kunji ask -f error.png "what's wrong?"`.
- **Undo and branch.** `/undo` takes back your last question and its answer; `/branch` continues
  in a copy of the chat and keeps the original. `/copy` puts the last answer on the clipboard.
- **Settings form.** **Settings** in the menu opens one full-screen form (currency, theme, chat
  saving, system prompt, update check). Light and dark themes (`display.theme`), and the home
  menu is available in Hindi (`display.language`).
- **Menu or commands.** Run `kunji` for an arrow-key menu that stays open until you exit;
  every action is also a command for scripts.
- **Looks professional.** Minimal monochrome design, responsive to any terminal size.

<!-- Demo clips hidden for now. Remove this comment wrapper to show them again.
<table>
<tr>
<td><img src="https://raw.githubusercontent.com/testwithsuraj/kunji/main/assets/compare.gif" alt="kunji compare: one prompt, three models, fastest and cheapest marked"><br><sub><b>Compare</b>: one prompt, several models</sub></td>
</tr>
</table>

<sub>Demos are recordings of the real CLI; answers come from a local mock server
(<code>scripts/demo/</code>), so no keys or money were used.</sub>
-->

## Install

One command. No Python needed, and `kunji` works in any folder afterwards.

**macOS / Linux**

```bash
curl -fsSL https://kunji.iamsuraj.me/install.sh | sh
```

**Windows** (PowerShell)

```powershell
irm https://kunji.iamsuraj.me/install.ps1 | iex
```

From Command Prompt instead:
`powershell -ExecutionPolicy ByPass -c "irm https://kunji.iamsuraj.me/install.ps1 | iex"`

The installer uses [uv](https://docs.astral.sh/uv/) to install kunji (and Python 3.11+ if you
don't have it) in its own folder, and adds `kunji` to your PATH. Open a new terminal and run
`kunji`. Update with `kunji upgrade`; uninstall with `uv tool uninstall kunji`.

<details>
<summary>Other ways: Homebrew, pip, pipx, uv, single file</summary>

| Method | Command |
| --- | --- |
| Homebrew (macOS, Linux) | `brew install testwithsuraj/tap/kunji` (once the tap is published, see below) |
| uv | `uv tool install kunji` |
| pipx | `pipx install kunji` |
| pip (Python 3.11+) | `python -m pip install kunji` (Windows: `py -m pip install kunji`) |
| Single file, no install | `kunji-windows-x64.exe`, `kunji-linux-x64`, `kunji-linux-arm64` (Raspberry Pi 4/5, ARM servers) or `kunji-macos-arm64` (Apple silicon) from the [latest release](https://github.com/testwithsuraj/kunji/releases/latest). Checksums are in `SHA256SUMS.txt` |

With pip, if `kunji` isn't found afterwards ("not recognized" / "command not found"), pip put
it in a folder that isn't on your PATH. `python -m kunji` always works, or use the installer
above. The command is lowercase: `kunji`.

**Linux ARM64 single file:** `kunji-linux-arm64` needs glibc 2.35 or newer (Debian 12, Ubuntu 22.04
and later). Check with `ldd --version`; on an older system use the installer or pip.

**macOS single file:** the download is not signed yet, so Gatekeeper blocks it ("cannot be
opened because the developer cannot be verified"). Download only from the official
[GitHub release page](https://github.com/testwithsuraj/kunji/releases/latest), and first check
the file against `SHA256SUMS.txt` from the same release: run `shasum -a 256 kunji-macos-arm64`
and compare the result with the matching line (or run
`shasum -a 256 -c SHA256SUMS.txt --ignore-missing` in the folder with both files). To also prove the file was built by this repository's release workflow, run
`gh attestation verify kunji-macos-arm64 --repo testwithsuraj/kunji --signer-workflow testwithsuraj/kunji/.github/workflows/release.yml` (see [SECURITY.md](SECURITY.md#verifying-a-release)). Only if it
matches, either right-click the file in Finder and choose **Open**, or run
`xattr -d com.apple.quarantine kunji-macos-arm64` and then `chmod +x kunji-macos-arm64`. The installer above is not affected.

</details>

`winget` and Scoop packages are on the [roadmap](ROADMAP.md). The Homebrew formula is in
[packaging/homebrew](packaging/homebrew/); `brew install` works once the tap repository is published.

## Quick start

```bash
kunji                     # opens the menu: add a provider, then start a chat
```

Prefer commands? `kunji keys add`, then `kunji chat`.

Free and local? Install [Ollama](https://ollama.com), then `kunji keys add ollama`.

## Commands

| Command | What it does |
| --- | --- |
| `kunji` | Interactive menu (stays open until you choose Exit) |
| `kunji chat` | Chat (`-m provider:model`, `-s "system prompt"` or `--system-file prompt.md`, `-c` continue last, `--resume <id>`) |
| `kunji ask "…"` | One-shot answer. Reads piped input. `-f file` to attach, `--system-file` for a system prompt from a file, `--raw` for scripts |
| `kunji do "…"` | Describe a command, review it with its risks, then choose Run, Edit or Cancel. Never runs without you ([guide](docs/shell-mode.md)) |
| `kunji @name "…"` | Run a saved prompt, e.g. `kunji @commit`, `git diff \| kunji @review` |
| `kunji prompts` | List prompts; `add`, `edit`, `show`, `remove` your own |
| `kunji history` | Saved chats; `search`, `show`, `export` (Markdown, or `--format json`), `delete` |
| `kunji compare "…" -m a -m b` | Same prompt to several models, side by side |
| `kunji keys add [provider]` | Add or replace a key (verified, then saved to the keychain) |
| `kunji keys list` / `test` / `remove` | Manage keys (always masked); `keys list --json` for scripts |
| `kunji models [provider]` | Live model list with prices |
| `kunji use provider:model` | Set your default model |
| `kunji providers` | Supported providers; `providers add` for custom servers |
| `kunji usage` | Tokens and cost per model (stored locally only); `--by day` for a daily table with a bar chart (table only, no `--json` or `--csv`); `--provider` and `--model` to filter; `--json` or `--csv` for scripts and spreadsheets (per model and per request). If no cost is known, the bar shows request count |
| `kunji budget set <provider\|all> <amount>` | Daily spending limit (`kunji budget show --json` for scripts) |
| `kunji config show` / `get` / `set` / `unset` / `path` | Settings |
| `kunji doctor` | Check Python, config, keychain and providers (`--json` for bug reports) |
| `kunji upgrade` | Update kunji (`--check` only looks) |

### In chat

| Input | Action |
| --- | --- |
| `/help` | Show commands and shortcuts |
| `/model provider:model` | Switch model (tab completes) |
| `/models [filter]` | List models of the current provider |
| `/cost` | Session and today's cost |
| `/context` | Show which project instructions file (`KUNJI.md` / `AGENTS.md`) is loaded for this chat |
| `/tokens` | Size of the conversation and the next message's input cost |
| `/file path` | Attach a text file or an image (PNG/JPEG/WebP/GIF) to your next message (tab completes paths) |
| `@name text` | Use a saved prompt, e.g. `@explain this error` |
| `/prompts` · `/history` | List saved prompts · recent chats |
| `/system …` | Set the system prompt (`/system @name` uses a saved prompt) |
| `/think off\|low\|medium\|high` · `/thoughts` | Set reasoning effort for this chat · show the reasoning behind the last answer |
| `/retry [provider:model]` · `/new` / `/clear` · `/save [file]` | Regenerate (optionally with another model, once) · new conversation · export markdown |
| `/edit` | Edit your last message in `$VISUAL` / `$EDITOR` and resend it |
| `/undo` | Remove your last question and its answer (repeat to go back further); spent cost is not refunded |
| `/branch` | Save this chat and continue in a new copy; `kunji history show <id>` shows where it came from |
| `/copy` | Copy the latest assistant response; `/copy code` copies its last code block, `/copy code 2` block 2, `/copy all` the whole response |
| `/exit` · `/quit` · `/q` | Leave the chat |
| `enter` · `alt+enter` / `ctrl+j` | Send · new line |
| `ctrl+r` | Search earlier messages (Enter puts the match in the input) |
| `ctrl+k` | Command palette: search commands, `@prompts`, models, aliases and recent chats |
| `ctrl+c` · `ctrl+d` | Stop the reply · quit |

## Providers

| ID | Provider | Key env variable |
| --- | --- | --- |
| `openai` | OpenAI | `OPENAI_API_KEY` |
| `anthropic` | Anthropic | `ANTHROPIC_API_KEY` |
| `gemini` | Google Gemini | `GEMINI_API_KEY` / `GOOGLE_API_KEY` |
| `vertex` | Google Vertex AI | none (uses `gcloud` or a service account file) |
| `groq` | Groq | `GROQ_API_KEY` |
| `openrouter` | OpenRouter | `OPENROUTER_API_KEY` |
| `deepseek` | DeepSeek | `DEEPSEEK_API_KEY` |
| `mistral` | Mistral | `MISTRAL_API_KEY` |
| `xai` | xAI | `XAI_API_KEY` |
| `together` | Together AI | `TOGETHER_API_KEY` |
| `deepinfra` | DeepInfra | `DEEPINFRA_API_KEY` |
| `cerebras` | Cerebras | `CEREBRAS_API_KEY` |
| `sambanova` | SambaNova Cloud | `SAMBANOVA_API_KEY` |
| `fireworks` | Fireworks AI | `FIREWORKS_API_KEY` |
| `huggingface` | Hugging Face | `HF_TOKEN` |
| `perplexity` | Perplexity | `PERPLEXITY_API_KEY` |
| `bedrock` | Amazon Bedrock | `AWS_BEARER_TOKEN_BEDROCK` |
| `moonshot` | Moonshot AI (Kimi) | `MOONSHOT_API_KEY` |
| `qwen` | Alibaba Qwen | `DASHSCOPE_API_KEY` |
| `zai` | Z.ai (GLM) | `ZAI_API_KEY` |
| `minimax` | MiniMax | `MINIMAX_API_KEY` |
| `cohere` | Cohere | `COHERE_API_KEY` |
| `nvidia` | NVIDIA NIM | `NVIDIA_API_KEY` |
| `nebius` | Nebius Token Factory | `NEBIUS_API_KEY` |
| `vercel` | Vercel AI Gateway | `AI_GATEWAY_API_KEY` |
| `azure` | Azure OpenAI | `AZURE_OPENAI_API_KEY` |
| `ollama` | Ollama (local) | none |

Bedrock uses a [Bedrock API key](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html).
The region comes from `providers.bedrock.region` or `AWS_REGION` (default `us-east-1`):
`kunji chat -m bedrock:anthropic.claude-3-5-sonnet-20241022-v2:0`.

Any OpenAI-compatible server (LM Studio, vLLM, LiteLLM proxy…):

```bash
kunji providers add lmstudio --base-url http://localhost:1234/v1 --no-key
```

## Security and privacy

- API keys are stored **only** in your operating system's credential store, or read from
  environment variables. They are sent **only** to the provider they belong to.
- Kunji's config file never contains keys. Errors are scrubbed so keys never appear on screen.
- Usage and cost history stay on your machine (`kunji config path`).
- Network calls kunji makes on its own: the public model price list (OpenRouter, plus this
  repo's `catalog/pricing.json`) and the PyPI version check. Neither sends anything about you.
  Turn them off with `kunji config set network.catalog false` and
  `kunji config set updates.check false`.
- Found a vulnerability? Please follow [SECURITY.md](SECURITY.md).

Details: [docs/PRIVACY.md](docs/PRIVACY.md).

## Configuration

```bash
kunji config set display.currency INR
kunji config set display.usd_rate 84          # your conversion rate
kunji budget set all 200                      # ₹200/day across every provider
kunji config set fallback '["groq:llama-3.3-70b-versatile", "ollama:qwen2.5"]'
```

All options: [docs/CONFIG.md](docs/CONFIG.md). Every command with examples: [docs/COMMANDS.md](docs/COMMANDS.md). Full documentation: **[kunji.iamsuraj.me/docs](https://kunji.iamsuraj.me/docs/)**.

## Free and Pro

Everything that runs on your machine is **free and open source, forever** — chat,
switching, keys, cost meter, budgets, compare, fallback, pipes. A future optional
**Pro** plan will add cloud features that need a server (sync across devices, shared team
keys with per-person budgets, a smart router). See [ROADMAP.md](ROADMAP.md).

## Contributing

Bug reports, ideas and pull requests are welcome — start with
[CONTRIBUTING.md](CONTRIBUTING.md). Architecture overview: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Contributors

Thanks to everyone who has helped build kunji ([emoji key](https://allcontributors.org/docs/en/emoji-key)):

<!-- ALL-CONTRIBUTORS-LIST:START - Do not remove or modify this section -->
<!-- prettier-ignore-start -->
<!-- markdownlint-disable -->
<table>
  <tbody>
    <tr>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/testwithsuraj"><img src="https://github.com/testwithsuraj.png?size=100" width="100px;" alt="testwithsuraj"/><br /><sub><b>Suraj</b></sub></a><br /><a href="https://github.com/testwithsuraj/kunji/commits?author=testwithsuraj" title="Code">💻</a> <a href="#maintenance-testwithsuraj" title="Maintenance">🚧</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/imanr236"><img src="https://avatars.githubusercontent.com/u/66421964?v=4?s=100" width="100px;" alt="Iman Rashidi"/><br /><sub><b>Iman Rashidi</b></sub></a><br /><a href="#data-imanr236" title="Data">🔣</a> <a href="https://github.com/testwithsuraj/kunji/commits?author=imanr236" title="Tests">⚠️</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/cascade80"><img src="https://avatars.githubusercontent.com/u/191756690?v=4?s=100" width="100px;" alt="Ayush"/><br /><sub><b>Ayush</b></sub></a><br /><a href="https://github.com/testwithsuraj/kunji/commits?author=cascade80" title="Code">💻</a> <a href="https://github.com/testwithsuraj/kunji/commits?author=cascade80" title="Tests">⚠️</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/AlbertSabirzianov"><img src="https://github.com/AlbertSabirzianov.png?size=100" width="100px;" alt="AlbertSabirzianov"/><br /><sub><b>Albert Sabirzianov</b></sub></a><br /><a href="https://github.com/testwithsuraj/kunji/commits?author=AlbertSabirzianov" title="Code">💻</a> <a href="https://github.com/testwithsuraj/kunji/commits?author=AlbertSabirzianov" title="Tests">⚠️</a> <a href="https://github.com/testwithsuraj/kunji/commits?author=AlbertSabirzianov" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/HarshRajSinghania"><img src="https://github.com/HarshRajSinghania.png?size=100" width="100px;" alt="Harsh Raj Singhania"/><br /><sub><b>Harsh Raj Singhania</b></sub></a><br /><a href="https://github.com/testwithsuraj/kunji/commits?author=HarshRajSinghania" title="Documentation">📖</a></td>
      <td align="center" valign="top" width="14.28%"><a href="https://github.com/tushar22199"><img src="https://github.com/tushar22199.png?size=100" width="100px;" alt="tushar22199"/><br /><sub><b>Tushar</b></sub></a><br /><a href="https://github.com/testwithsuraj/kunji/commits?author=tushar22199" title="Code">💻</a></td>
    </tr>
  </tbody>
</table>

<!-- markdownlint-restore -->
<!-- prettier-ignore-end -->

<!-- ALL-CONTRIBUTORS-LIST:END -->

This project follows the [all-contributors](https://allcontributors.org) specification.
Contributions of any kind are welcome!

## License

[Apache-2.0](LICENSE). "kunji" and the kunji logo are not covered by the license; please
use a different name for forks.
