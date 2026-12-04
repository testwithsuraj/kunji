"""Find local model servers (`kunji providers scan`).

Probes a fixed list of well-known ports on 127.0.0.1 with `GET /v1/models`. It only runs when the
user runs the command, never leaves the machine and ignores proxy settings.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

HOST = "127.0.0.1"
TIMEOUT = 1.0


@dataclass(frozen=True)
class KnownServer:
    id: str
    name: str
    port: int


KNOWN_SERVERS: tuple[KnownServer, ...] = (
    KnownServer("ollama", "Ollama", 11434),
    KnownServer("lmstudio", "LM Studio", 1234),
    KnownServer("llamacpp", "llama.cpp", 8080),
    KnownServer("vllm", "vLLM", 8000),
    KnownServer("jan", "Jan", 1337),
)


@dataclass(frozen=True)
class Found:
    server: KnownServer
    base_url: str
    models: int


def probe(
    server: KnownServer, transport: httpx.BaseTransport | None = None, timeout: float = TIMEOUT
) -> Found | None:
    """Ask one server for its models. None when nothing answers with an OpenAI-style list."""
    base_url = f"http://{HOST}:{server.port}/v1"
    try:
        # trust_env=False: never route a localhost probe through a proxy.
        with httpx.Client(timeout=timeout, trust_env=False, transport=transport) as client:
            response = client.get(f"{base_url}/models")
        response.raise_for_status()
        data = response.json().get("data")
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    if not isinstance(data, list):
        return None
    return Found(server, base_url, len(data))


def scan(transport: httpx.BaseTransport | None = None, timeout: float = TIMEOUT) -> list[Found]:
    found = (probe(s, transport, timeout) for s in KNOWN_SERVERS)
    return [f for f in found if f is not None]
