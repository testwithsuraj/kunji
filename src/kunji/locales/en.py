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
    "vertex.login": "Google login",
    "vertex.state.login": "LOGIN",
    "vertex.src.file_missing": "service account file from {where} was not found",
    "vertex.src.file": "service account file from {where}",
    "vertex.src.none": "gcloud not found and no service account file set",
    "vertex.src.gcloud": "gcloud (gcloud auth print-access-token)",
    "vertex.sa.read": "Could not read the Google service account file.",
    "vertex.sa.read_hint": (
        "Check providers.vertex.credentials or GOOGLE_APPLICATION_CREDENTIALS. ({error})"
    ),
    "vertex.sa.json": "The Google service account file is not valid JSON.",
    "vertex.sa.fresh_key": "Download a fresh key from IAM & Admin > Service Accounts.",
    "vertex.sa.not_key": "That file is not a Google service account key.",
    "vertex.sa.not_key_hint": (
        "It needs type, client_email and private_key. For your own "
        "login, unset it and use: gcloud auth login"
    ),
    "vertex.sa.private_key": (
        "The private key in the Google service account file could not be read."
    ),
    "vertex.sa.not_rsa": "The service account private key is not an RSA key.",
    "vertex.token.unreachable": "Could not reach Google to sign in: {detail}",
    "vertex.token.rejected": "Google rejected the service account ({status})",
    "vertex.token.rejected_hint": "Check that the key is active and the account may use Vertex AI.",
    "vertex.gcloud.none": "No Google credentials found.",
    "vertex.gcloud.none_hint": (
        "Install gcloud and run: gcloud auth login   (or set "
        "GOOGLE_APPLICATION_CREDENTIALS to a service account file)"
    ),
    "vertex.gcloud.run": "Could not run gcloud ({error}).",
    "vertex.gcloud.run_hint": "Try it yourself: gcloud auth print-access-token",
    "vertex.gcloud.token": "gcloud could not give an access token",
    "vertex.gcloud.token_hint": "Sign in with: gcloud auth login",
    "vertex.project.unset": "No Google Cloud project set for Vertex AI.",
    "vertex.project.unset_hint": (
        "Set it with: kunji config set providers.vertex.project <project-id>"
    ),
    "vertex.refused": "{name} refused the credentials ({status})",
    "vertex.refused_hint": (
        "Check the project, the Vertex AI API is enabled, and the "
        "account has the 'Vertex AI User' role. Run: kunji doctor"
    ),
    "doctor.vertex.ok": "Vertex AI credentials",
    "doctor.vertex.fail": "Vertex AI has no credentials",
    "doctor.vertex.fix": "run: gcloud auth login",
    "doctor.vertex.fix_file": (
        "fix or unset providers.vertex.credentials / GOOGLE_APPLICATION_CREDENTIALS"
    ),
    "vertex.base_url.insecure": (
        "The Vertex AI base_url must use https, or your token would be sent in clear text."
    ),
    "vertex.base_url.insecure_hint": "Use an https:// address or remove providers.vertex.base_url.",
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
