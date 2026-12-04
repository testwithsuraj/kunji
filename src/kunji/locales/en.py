"""English text. This is the source of truth: every key used in the code must exist here.

Keys are `screen.part.name`. `{name}` fields are filled in by `t(key, name=...)` and must appear
in every translation too. `python scripts/check_i18n.py` verifies all of this.
"""

MESSAGES: dict[str, str] = {
    # Shared by every picker
    "picker.hint": "(↑/↓ enter · ctrl+c back)",
    # Home menu: header
    "home.tagline": "your keys · every model · one terminal",
    "home.header.default_model": "Default model",
    "home.header.provider": "Provider",
    "home.header.providers": "Providers",
    "home.header.today": "Today",
    "home.header.state": "State",
    "home.header.not_set": "not set",
    "home.state.ready": "READY",
    "home.state.setup": "SETUP",
    # Home menu: first run
    "home.welcome": (
        "Welcome! Add your first provider to get started. Free options: Groq, Gemini, or Ollama "
        "(local)."
    ),
    # Home menu: the list
    "home.menu.question": "What would you like to do?",
    "home.menu.add_provider": "Add a provider",
    "home.menu.add_provider_note": "start here",
    "home.menu.new_chat": "Start a new chat",
    "home.menu.continue": "Continue last chat",
    "home.menu.history": "Open a saved chat",
    "home.menu.prompt": "Run a saved prompt",
    "home.menu.compare": "Compare models",
    "home.menu.model": "Change default model",
    "home.menu.providers": "Providers and keys",
    "home.menu.usage": "Usage and budgets",
    "home.menu.settings": "Settings",
    "home.menu.doctor": "Check setup (doctor)",
    "home.menu.upgrade": "Upgrade kunji",
    "home.menu.upgrade_note": "{version} is ready",
    "home.menu.exit": "Exit",
    "home.bye": "bye",
    # Error cards
    "errors.try": "Try",
    "errors.details": "Details",
    "errors.provider": "the provider",
    "errors.model": "that name",
    "errors.auth.title": "Key rejected",
    "errors.auth.reason": (
        "{name} did not accept your API key. It may be wrong, expired or revoked."
    ),
    "errors.notfound.title": "Model not found",
    "errors.notfound.reason": "{name} has no model called {model}.",
    "errors.notfound.close": "Close matches: {matches}.",
    "errors.credits.title": "Out of credits",
    "errors.credits.reason": "{name} says this account has no credits or quota left.",
    "errors.rate.title": "Rate limit reached",
    "errors.rate.reason": "{name} is limiting your requests. Wait a moment and try again.",
    "errors.rate.reason_wait": "{name} is limiting your requests. Wait {wait} and try again.",
    "errors.context.title": "Conversation too long",
    "errors.context.reason": (
        "The conversation is longer than {name} accepts for this model. Drop the last turn, "
        "start a new chat, or pick a model with a larger context window."
    ),
    "errors.timeout.title": "No answer in time",
    "errors.timeout.reason": "{name} did not answer within {seconds} s.",
    "errors.dns.title": "Cannot find the server",
    "errors.dns.reason": "The address for {name} could not be looked up. Check your connection.",
    "errors.proxy.title": "Proxy problem",
    "errors.proxy.reason": "The connection to {name} failed at the proxy. Check the proxy setting.",
    "errors.network.title": "Cannot connect",
    "errors.network.reason": "Could not connect to {name}. Check your connection.",
    "errors.server.title": "Provider error",
    "errors.server.reason": "{name} had a problem on its side. This is usually temporary.",
    "errors.other.title": "Request failed",
    "errors.budget.title": "Daily budget reached",
    "errors.budget.reason": "You have used {spent} of {limit} today for {scope}.",
    "project.using": "using {name} ({tokens} tokens)",
    "project.truncated": "{name} is longer than {kb} KB; only the first {kb} KB are used.",
    "project.none": (
        "No project instructions loaded "
        "(KUNJI.md or AGENTS.md in this folder or a parent up to the git root)."
    ),
    "project.edit_note": (
        "Changes to the file apply to the next chat. /system replaces these instructions."
    ),
}
