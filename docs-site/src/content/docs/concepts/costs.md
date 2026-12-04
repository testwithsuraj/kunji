---
title: "How costs are calculated"
description: "How kunji works out the cost of each AI answer from token counts and public price lists, and how accurate it is."
sidebar:
  order: 2
---

AI providers charge per **token**: roughly ¾ of a word. You pay for the tokens you send
(**input**: your message plus the conversation so far) and the tokens you get back
(**output**: the answer).

```bash
kunji usage -d 7    # tokens and cost per model, last 7 days
```

## The formula

```
cost = input tokens × input price + output tokens × output price
```

Prices are per million tokens, in US dollars, then converted to your
[display currency](/docs/guides/costs-and-budgets/).

## Cached input and reasoning tokens

Providers can reuse the start of a prompt they have seen recently (**prompt caching**). That
cached part is billed at a lower rate, so kunji counts it separately:

```
cost = normal input × input price
     + cached input × cached price
     + cache-write input × cache-write price
     + output tokens × output price
```

- **OpenAI-style answers** (OpenAI, OpenRouter and most compatible providers) report
  `prompt_tokens_details.cached_tokens`. These are already inside `prompt_tokens`, so kunji
  charges `prompt_tokens − cached_tokens − cache_write_tokens` at the normal rate. Some
  providers also report `cache_write_tokens` for models that charge for cache writes; those
  are inside `prompt_tokens` too.
- **Anthropic** reports `cache_read_input_tokens` and `cache_creation_input_tokens` separately
  from `input_tokens`. kunji adds the three together as the answer's input total, so the
  "in" count you see includes cached tokens.
- **Reasoning tokens** (`completion_tokens_details.reasoning_tokens`) come from OpenAI-style
  answers only; Anthropic does not report them. They are already inside the output count and billed as output. kunji records them in the
  usage log but never charges them twice.

**When no cached price is known, kunji prices that input at the normal input rate.** For
cache reads this over-states the cost, because they are normally cheaper. A missing cache-write
price can go the other way: some providers (Anthropic, for example) charge more than the normal
rate for cache writes, so the estimate can be lower than your bill.

A model's cached prices come from OpenRouter's list (`input_cache_read`, `input_cache_write`), from kunji's curated list, or from your own `[pricing."provider:model"]`
entry (`cache_read`, `cache_write`, in USD per 1M tokens). If only the cached-read price is
known, cache writes are still priced at the normal input rate.

The usage log (`usage.jsonl`) stores the extra counts as optional `cached_in`,
`cache_write_in` and `reasoning_out` fields. Older logs without them keep working. `kunji usage`
output and its `--json` and `--csv` columns are unchanged.

## Where token counts come from

Most providers tell kunji exactly how many tokens each answer used. When one doesn't, kunji
estimates (about 4 characters per token) and marks the numbers with `~`.

## Where prices come from

kunji looks for a price in this order and uses the first it finds:

1. **Your own price** in `config.toml` (`[pricing."provider:model"]`)
2. **kunji's curated list** in the project repository
3. **OpenRouter's public model list**, matched to your model's name

Lists are downloaded at most once a day and cached. If no price is found, the cost shows as `—`.

## Why chats get more expensive

Each message sends the **whole conversation so far** as input, so long chats cost more per
message. Start a fresh one with `/new` when you change topic.

## How accurate is it?

Usually close, but it's an estimate: prices change, some providers charge extra for long
contexts, cache lifetimes (for example Anthropic's 1-hour cache) can cost more than the
standard rate kunji uses, and name matching can miss. Your provider's billing page is the
real number.
