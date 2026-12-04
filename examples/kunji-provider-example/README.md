# kunji-provider-example

A small kunji provider plugin that echoes your message back. It makes no real network
calls: its HTTP requests are answered by a local `httpx.MockTransport`. Copy it as a
starting point; the guide is `docs/WRITING_PLUGINS.md` in the kunji repository.

```bash
pip install -e examples/kunji-provider-example
kunji config set plugins.allow '["example"]'
export KUNJI_EXAMPLE_KEY=any-value-here        # or: kunji keys add example
kunji providers                                # "example" is listed as a plugin
kunji ask -m example:echo "hello"
```
