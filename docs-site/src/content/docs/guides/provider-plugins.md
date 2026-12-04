---
title: "Write a provider plugin"
description: "Add a non-OpenAI-compatible provider to kunji with a Python package, and how to allow plugins safely."
sidebar:
  order: 11
---

A provider plugin is a separate Python package that teaches kunji a provider that does not speak
the OpenAI chat-completions format: Cohere, AWS Bedrock, Azure OpenAI with its own sign-in, a
company gateway. If the service is OpenAI-compatible, you do not need a plugin: use
[`kunji providers add`](/docs/guides/custom-servers/).

## For users: install and allow a plugin

Plugins are code from other people, running with your permissions and next to your API keys.
Because of that kunji loads **nothing by default**. Installing a plugin is not enough; you also
name it:

```bash
uv tool install kunji --with kunji-provider-bedrock    # or: pipx inject kunji kunji-provider-bedrock
kunji providers                                        # says "Installed plugins not loaded: bedrock"
kunji config set plugins.allow '["bedrock"]'           # the entry point name, see the plugin's README
kunji keys add bedrock
kunji ask -m bedrock:some-model "hello"
```

- `plugins.allow` is a list of **entry point names**. Only those are imported.
- `kunji config set plugins.enabled false` turns plugins off completely, whatever `plugins.allow` says.
- `kunji providers` marks loaded plugins with the type `plugin`. `kunji doctor` has a **Plugins**
  row: `bedrock 0.1.0 loaded`, `foo 1.0 not allowed (...)`, or `bar 2.0 failed: <reason>`.
- A plugin that fails to import, returns something unusable, or targets a different plugin API
  version is skipped and shown in `kunji doctor`. kunji keeps working.
- A plugin cannot replace a built-in or custom provider, or another plugin. The first one wins and
  the other is shown as skipped.
- Plugins are found in the same Python environment as kunji. The standalone single-file download
  cannot load plugins; install kunji with uv, pipx or pip instead.
- Keys work as for any provider: environment variable or OS keychain, never `config.toml`.

## For authors: write a plugin

A complete working example is in
[`examples/kunji-provider-example`](https://github.com/testwithsuraj/kunji/tree/main/examples/kunji-provider-example).

### 1. The entry point

In your package's `pyproject.toml`:

```toml
[project.entry-points."kunji.providers"]
bedrock = "kunji_provider_bedrock:plugin"
```

The name on the left (`bedrock`) is what users put in `plugins.allow`. The value points at a
function that takes no arguments and returns a `ProviderPlugin`:

```python
# kunji_provider_bedrock/__init__.py
from kunji.plugin_api import API_VERSION, ProviderPlugin, ProviderSpec

SPEC = ProviderSpec(
    id="bedrock",                      # lowercase letters, digits, "-"; up to 32 characters
    name="AWS Bedrock",
    kind="plugin",                     # kunji sets this for you
    base_url="https://bedrock-runtime.us-east-1.amazonaws.com",
    env_vars=("BEDROCK_API_KEY",),     # used by `kunji keys add` and the environment
    key_url="https://console.aws.amazon.com/bedrock",
)

def plugin() -> ProviderPlugin:
    return ProviderPlugin(api_version=API_VERSION, spec=SPEC, provider_class=BedrockProvider)
```

### 2. The provider class

Subclass `Provider` from `kunji.plugin_api`. The base class builds the HTTP client
(`self.client`, an `httpx.Client` with kunji's timeouts and proxy settings) and keeps the key in
`self.api_key`. You implement two methods:

```python
class BedrockProvider(Provider):
    def list_models(self) -> list[str]: ...

    def stream(self, model, messages, system="", max_tokens=4096) -> Iterator[StreamEvent]: ...
```

- `stream` yields `StreamEvent(text="...")` for each piece of the answer, then **one**
  `StreamEvent(usage=Usage(input_tokens=..., output_tokens=...))` with the totals. Cached and
  reasoning tokens are subsets of those totals, not extra. If the service reports no numbers, set
  `estimated=True`. `Message.wire_text()` is the text to send for a message.
- Report problems with `ProviderError(message, status=..., retryable=..., hint=..., retry_after=...)`
  so retry, fallback and budgets work as for built-in providers. HTTP plugins can call
  `self._error_from_response(response)` and `self._network_error(exc)`, which map 401, 404, 429
  and 5xx the same way the built-ins do.
- Any other exception raised by your code is caught by kunji and shown as
  `<name> plugin crashed: ...` with the key removed, so users never see a traceback. Raise
  `ProviderError` yourself when you know what went wrong.

### 3. Keys

kunji looks the key up (environment variables in `env_vars`, then the OS keychain, which
`kunji keys add <id>` fills) and passes it as `api_key`. Do not import `keyring`, read other
secrets from disk, print the key, or put it in an error message. Run anything you put into an
error through `redact(text, self.api_key)`.

Version 1 supports providers with a single secret. A provider that needs several credentials
(AWS access key, secret and region) can set `needs_key=False` and read its own environment
variables.

### 4. What you may import

Only `kunji.plugin_api`: `API_VERSION`, `Provider`, `ProviderSpec`, `ProviderPlugin`, `Message`,
`StreamEvent`, `Usage`, `ProviderError`, `redact`, `token_count`. Anything else in kunji can change
in any release.

`API_VERSION` is a whole number that increases only when this interface breaks. A plugin written
for a different number is skipped, and `kunji doctor` says which versions are involved.

### 5. Test it without a network

Pass an `httpx.MockTransport` as `transport` (kunji does the same in its own tests), so tests
never reach the real service:

```python
provider = BedrockProvider(SPEC, "test-key-12345678", transport=httpx.MockTransport(handler))
events = list(provider.stream("model", [Message("user", "hi")]))
```

Then install your package next to kunji (`pip install -e .`), allow it, and try
`kunji providers`, `kunji doctor` and `kunji ask -m <id>:<model> "hi"`.
