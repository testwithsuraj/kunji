---
title: "AI providers"
description: "Every AI provider kunji supports, how to get an API key for each, and which ones are free."
sidebar:
  order: 0
---

kunji works with these providers. You need your own API key for each one you use, except
Ollama, which runs on your computer, and Google Vertex AI, which signs in with your Google
Cloud account instead of a key.

| Provider | Id | Free option | Guide |
| --- | --- | --- | --- |
| OpenAI | `openai` | No | [Set up](/docs/providers/openai/) |
| Anthropic | `anthropic` | No | [Set up](/docs/providers/anthropic/) |
| Google Gemini | `gemini` | Free tier | [Set up](/docs/providers/gemini/) |
| Google Vertex AI | `vertex` | No | [Set up](/docs/providers/vertex/) |
| Groq | `groq` | Free tier | [Set up](/docs/providers/groq/) |
| OpenRouter | `openrouter` | Some free models | [Set up](/docs/providers/openrouter/) |
| DeepSeek | `deepseek` | No | [Set up](/docs/providers/deepseek/) |
| Mistral | `mistral` | Free tier | [Set up](/docs/providers/mistral/) |
| xAI | `xai` | No | [Set up](/docs/providers/xai/) |
| Together AI | `together` | No | [Set up](/docs/providers/together/) |
| DeepInfra | `deepinfra` | No | [Set up](/docs/providers/deepinfra/) |
| Cerebras | `cerebras` | Free tier | [Set up](/docs/providers/cerebras/) |
| SambaNova Cloud | `sambanova` | Free tier | [Set up](/docs/providers/sambanova/) |
| Fireworks AI | `fireworks` | No | [Set up](/docs/providers/fireworks/) |
| Hugging Face | `huggingface` | No | [Set up](/docs/providers/huggingface/) |
| Perplexity | `perplexity` | No | [Set up](/docs/providers/perplexity/) |
| Amazon Bedrock | `bedrock` | No | [Set up](/docs/providers/bedrock/) |
| Moonshot AI (Kimi) | `moonshot` | No | [Set up](/docs/providers/moonshot/) |
| Alibaba Qwen | `qwen` | No | [Set up](/docs/providers/qwen/) |
| Z.ai (GLM) | `zai` | No | [Set up](/docs/providers/zai/) |
| MiniMax | `minimax` | No | [Set up](/docs/providers/minimax/) |
| Cohere | `cohere` | No | [Set up](/docs/providers/cohere/) |
| NVIDIA NIM | `nvidia` | No | [Set up](/docs/providers/nvidia/) |
| Nebius Token Factory | `nebius` | No | [Set up](/docs/providers/nebius/) |
| Vercel AI Gateway | `vercel` | No | [Set up](/docs/providers/vercel/) |
| Azure OpenAI | `azure` | No | [Set up](/docs/providers/azure/) |
| Ollama (local) | `ollama` | Always free | [Set up](/docs/providers/ollama/) |

Free tiers change over time; check each provider's site.

```bash
kunji providers    # list every supported provider
```

## Add a provider

```bash
kunji keys add            # pick from the list
kunji keys add gemini     # or name it directly
```

kunji checks the key with the provider before saving it in your OS keychain. A wrong key is
never saved.

## Anything else

Any server with an OpenAI-compatible API also works; see
[Custom servers](/docs/guides/custom-servers/).

## See what you have

```bash
kunji providers      # every supported provider and whether you have a key
kunji keys list      # your keys, masked
kunji keys test      # check they still work
```
