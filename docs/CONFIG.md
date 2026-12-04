# Configuration

Settings live in `config.toml` (find it with `kunji config path`). Edit the file directly
or use `kunji config set <key> <value>`. API keys are never stored here.

```toml
default_model = "anthropic:claude-sonnet-4-5"   # provider:model
fallback = ["groq:llama-3.3-70b-versatile", "ollama:qwen2.5"]

[chat]
system_prompt = ""        # default system prompt
max_tokens = 4096         # max tokens per answer
project_file = true       # add KUNJI.md or AGENTS.md from the current repo to the system prompt
history = true            # save chats on this computer (kunji history)
keep_days = 0             # delete chats unused for this many days, when starting a chat or the menu (0 = off)
encrypt = false           # encrypt newly saved chats (set it with: kunji config set chat.encrypt true)

[display]
currency = "USD"          # USD, INR, EUR, GBP, JPY, BRL, CNY, KRW, IDR, AUD, CAD, CHF, SGD, AED,
                          # PKR, BDT, NGN, TRY, RUB get a symbol; any other code works too
usd_rate = 1.0            # how many units of your currency per 1 USD
max_width = 100           # cap for content width on wide terminals
theme = "dark"            # "dark", "light" (for white backgrounds) or "auto" (reads COLORFGBG, else dark)
language = "en"           # "en" or "hi" (Hindi). Only the home menu is translated so far
motion = true             # false stops the light moving across "Thinking…"

[security]
secret_scan = true        # before sending, check messages and attached files for likely API keys, tokens and private keys (offline, regex only)

[budget.daily]            # in your display currency
all = 5                   # all providers combined
openai = 2

[updates]
check = true              # daily PyPI version check

[network]
catalog = true            # fetch public price lists (24h cache)
max_retry_wait = 10       # on HTTP 429, wait up to this many seconds (Retry-After) and retry once; 0 = never wait/retry
timeout = 180             # max seconds to wait for data from a provider (first token, and between chunks); raise for slow local models
connect_timeout = 10      # seconds to wait for a connection to open
# proxy = "http://proxy.example.com:8080"   # send kunji's requests through this HTTP(S) proxy, no password (unset = use HTTPS_PROXY etc.)

[cloud]
url = ""                  # kunji cloud (empty = off)
checkin = true

[providers.openai]        # written by `kunji keys add`
default_model = "gpt-4o-mini"
added = "2026-11-02T17:00:00+00:00"
# base_url = "https://my-proxy.example.com/v1"   # optional override

[custom_providers.lmstudio]   # written by `kunji providers add`
name = "LM Studio"
base_url = "http://localhost:1234/v1"
needs_key = false

[pricing."openai:gpt-4o-mini"]  # your own price override, USD per 1M tokens
input = 0.15
output = 0.60
# optional: cached input prices, same unit. If left out, cached input is priced at `input`.
# cache_read = 0.075
# cache_write = 0.15

[context_limits]   # your own context window size, in tokens (whole number above 0)
"openai:gpt-4o-mini" = 128000

[aliases]          # short names for provider:model
fast = "groq:llama-3.3-70b-versatile"
smart = "anthropic:claude-sonnet-4-5"
```

### Model aliases
An alias is a short name for a `provider:model`. Use it anywhere a model is accepted:
`kunji chat -m fast`, `kunji ask -m fast "…"`, `/model smart` in a chat, `kunji use fast`,
`kunji compare "…" -m fast -m smart`, `default_model = "fast"` and the entries in `fallback`.
Tab completion in chat lists your aliases.

- Names use lowercase letters, digits, `-` and `_` (up to 32 characters, no dots or colons).
- A target must be a full `provider:model`. An alias cannot point to another alias.
- A name with a `:` is always a `provider:model`, never an alias. If an alias has the same name
  as a provider id (say `groq`), the provider wins and the alias is never used.
  `kunji config set aliases.groq …` warns about this.
- Prices (`[pricing]`) and context sizes (`[context_limits]`) are looked up by the resolved
  `provider:model`, so write those with the real ref, not the alias.
- `kunji use fast` saves the resolved `groq:llama-3.3-70b-versatile` as your default, so
  changing the alias later does not move a default you already picked. To follow the alias,
  run `kunji config set default_model fast`.
- Saved chats and the usage log record the resolved `provider:model`.

### Rate limits (HTTP 429)
When a provider answers 429 with a `Retry-After` header (whole seconds or an HTTP date) and the wait is no longer than `network.max_retry_wait` seconds (default 10), `kunji chat` shows a countdown ("Rate limited, retrying in 4 s… (ctrl+c to skip)") and repeats the same request once. Press ctrl+c to skip the wait and go straight to your fallback model. A second 429, a longer wait, a missing or invalid header all fall back immediately. A `Retry-After` of 0 (or a date already past) retries once immediately. Set `max_retry_wait = 0` to turn this off: kunji never waits or retries. The `x-ratelimit-reset-*` headers are not used.

### Timeouts
`network.timeout` is the longest kunji waits for a provider to send more data (default 180): the gap before the first token and between later chunks, not a total deadline, so a long answer that keeps streaming is never cut off. Big local models (Ollama on a laptop) can take longer than that before the first token: raise it, e.g. `kunji config set network.timeout 600`. A small value makes kunji give up quickly instead. `network.connect_timeout` (default 10) is how long kunji waits to open the connection. Both must be positive numbers of seconds, at most 86400 (one day); `kunji config set` rejects anything else, and a bad value written into `config.toml` by hand is ignored and the default is used. When a request times out, the error names the setting to raise. These apply to every provider request (for example chat, `kunji ask`, `kunji compare`, `kunji models`, `kunji test` and `kunji keys test`); price lists and update checks keep their own short limits.

**Proxy.** Behind a company or college proxy, either set the usual environment variables or set a proxy only for kunji. kunji uses [httpx](https://www.python-httpx.org/), which reads `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` and `NO_PROXY` (and the lower-case versions) automatically. That covers every provider, the price lists and the update check, with no setting needed. `kunji config set network.proxy http://proxy.example.com:8080` sends those requests through that proxy instead, and it wins over the environment variables. Rules:

- The value must be an `http://` or `https://` URL with a host, optionally a user name and a port (an `https://` proxy gets a TLS connection from kunji). SOCKS proxies are not supported. A password is not accepted: `config.toml` is plain text, and kunji keeps secrets out of it. For a proxy that needs a password, put the full URL (`http://user:password@proxy.example.com:8080`) in the `HTTPS_PROXY` (for `https://` addresses) and `HTTP_PROXY` (for `http://` ones) environment variables, or in `ALL_PROXY` for both. `kunji config set` rejects a bad value; a bad value or a password already in `config.toml` is ignored, with a warning on stderr (once per run) and in `kunji doctor`. Remove the setting with `kunji config unset network.proxy`.
- With `network.proxy`, requests to loopback addresses (`localhost`, anything in `127.0.0.0/8`, `::1`, `::ffff:127.0.0.1`, `0.0.0.0`) never use the proxy, so a local Ollama or LM Studio keeps working. Other names that merely resolve to your own machine do go through it. Hosts, IP addresses and CIDR ranges in `NO_PROXY` also go direct, for example `NO_PROXY=internal.example.com,.corp.test,10.0.0.0/8,::1`. `NO_PROXY=*` sends everything direct. Entries kunji can't read are skipped.
- With only environment variables (no `network.proxy`) that loopback rule does not exist: add your local servers to `NO_PROXY` (`NO_PROXY=localhost,127.0.0.1,::1`), or requests to a local Ollama go to the proxy.
- To turn a proxy off, unset `network.proxy` and also unset the environment variables, or set `NO_PROXY=*`.
- `kunji doctor` shows `Proxy: none`, or the proxy used for HTTPS requests (the one providers use) and where it came from: the setting, or `HTTPS_PROXY` / `ALL_PROXY`. It says so when `NO_PROXY=*` makes every request go direct, and warns about an invalid `network.proxy` while still showing the proxy that is actually used. Passwords from environment variables are shown as `****`, also by `kunji config get` and `config show`.
- `network.proxy` does not apply to `kunji upgrade`: it hands over to the installer, which reads its own environment variables (uv: `HTTPS_PROXY`/`ALL_PROXY`; pip: `HTTPS_PROXY` or `--proxy`; the standalone installer: curl/PowerShell proxy settings).


### How Prices are Found
Kunji needs to know how much a model costs to track your budgets and display live costs. Because model prices change frequently, Kunji uses a three-tier fallback system to find the price. **The first match wins:**

1. **Your overrides:** You can manually set a price in this config file using the `[pricing."provider:model"]` format (see the example below). This is checked first and overrides everything else.
2. **Kunji's catalog:** If you haven't set an override, Kunji checks its built-in, curated list of prices. This list is maintained by the Kunji team for popular models.
3. **OpenRouter:** If the model isn't in the curated list, Kunji will fetch the public pricing data from OpenRouter's model list. This data is cached locally for 24 hours to avoid constant network requests.

*Note: All prices in the config and catalog are represented in **USD per 1 million tokens**, regardless of the display currency you choose.*

### Context window warning
`kunji chat` warns once when a conversation reaches 75% of the model's context window, for example `! This chat is ~150k tokens; claude-sonnet-4-5's limit is ~200k. /new starts fresh.` It then suggests `/new` or a model with a bigger window. Kunji adds the last answer's real input and output token counts to an estimate for the messages added since. If the provider gave no token count, it estimates from the history. Window sizes come from OpenRouter's public model list, cached with the prices for 24 hours (no extra request). A size in `[context_limits]` overrides that list. When no size is known, for example a local model, there is no warning. `/new` resets the warning.

## Shell mode

| Key | Default | Meaning |
| --- | --- | --- |
| `do.shell` | `""` | Shell for `kunji do` (`bash`, `zsh`, `fish`, `sh`, `pwsh`, `powershell`, `cmd`). Empty means detect it. `--shell` wins over it |
| `do.share_cwd` | `true` | Send the current folder and your home folder to the model with `kunji do` |

There is no setting that runs commands without asking. See [shell-mode.md](shell-mode.md).

## Examples

```bash
kunji config set display.currency INR
kunji config set display.usd_rate 84
kunji config set chat.max_tokens 8192
kunji config set fallback '["groq:llama-3.3-70b-versatile"]'
kunji config set updates.check false
kunji config set context_limits.openai:gpt-4.1 100000
kunji config set aliases.fast groq:llama-3.3-70b-versatile
kunji config unset chat.system_prompt
```

## Custom OpenAI-compatible servers

See [Custom providers](CUSTOM_PROVIDERS.md) for a short guide on adding LM Studio, vLLM, or any OpenAI-compatible server (URL, provider id, model reference, and API key).

## Environment variables

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, … | Provider keys (override the keychain) |
| `KUNJI_<PROVIDER>_API_KEY` | Key for any provider, e.g. `KUNJI_LMSTUDIO_API_KEY` |
| `KUNJI_CHAT_KEY` | Key for encrypted chats (base64, 32 bytes) where there is no keychain. Wins over the keychain |
| `KUNJI_HOME` | Keep config, data and cache in one folder |
| `NO_COLOR` | Disable colours |
