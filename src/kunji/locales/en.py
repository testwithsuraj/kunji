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
    "keys.where.file": "encrypted file",
    "keys.remove.deleted": "key deleted from {store}",
    "keys.remove.none": "no stored key",
    "keys.backend.invalid": (
        'keys.backend must be "keychain" or "file" (got {value}). '
        "To switch and move your keys, run: kunji keys migrate --to file"
    ),
    "keys.migrate.opt_to": "Where to keep keys: file or keychain.",
    "keys.migrate.unknown": "Unknown key store '{to}'.",
    "keys.migrate.unknown_hint": "Use: kunji keys migrate --to file   or   --to keychain",
    "keys.migrate.already": "Keys are already kept in the {store}.",
    "keys.migrate.moved": "Moved {count} keys to the {store}",
    "keys.migrate.moved_one": "Moved {count} key to the {store}",
    "keys.migrate.removed_old": "the old copies were removed",
    "keys.migrate.kept_old": "the old copies could not be removed: {names}",
    "keystore.keychain_read_failed": "Could not read the {name} key from the keychain: {error}",
    "keys.migrate.none_found": "no stored keys were found",
    "keys.migrate.missing": "No stored key for: {names}",
    "keys.migrate.choose_passphrase": "Choosing a passphrase",
    "keys.migrate.or_set_env": "Or set {env} for scripts",
    "doctor.keys.file_perms": "the keys file is readable by other users; run: chmod 600 {path}",
    "doctor.keys.file_label": "Keys: encrypted file",
    "doctor.keys.recommend_file": "store keys in an encrypted file: kunji keys migrate --to file",
    "keystore.passphrase_needed": "The encrypted keys file needs a passphrase.",
    "keystore.passphrase_needed_hint": "Set {env} for scripts, or run kunji in a terminal.",
    "keystore.prompt": "Keys passphrase: ",
    "keystore.prompt_repeat": "Repeat passphrase: ",
    "keystore.passphrase_empty": "The passphrase is empty.",
    "keystore.passphrase_mismatch": "The passphrases do not match.",
    "keystore.wrong": "Wrong passphrase, or the keys file is damaged.",
    "keystore.unchanged_file": "Nothing was changed. File: {path}",
    "keystore.read_failed": "Could not read the keys file: {error}",
    "keystore.bad_format": "The keys file is not in a format kunji understands.",
    "keystore.save_failed": "Could not save the keys file: {error}",
    "keystore.key_empty": "The API key is empty.",
    "keystore.unknown_store": "Unknown key store '{target}'. Use file or keychain.",
    "keystore.no_keychain": "No secure OS keychain is available on this system.",
    "keystore.no_keychain_migrate_hint": (
        "Keep using keys.backend = file, or install gnome-keyring or KWallet."
    ),
    "keystore.readback_file": "The encrypted file did not read back correctly; nothing removed.",
    "keystore.readback_keychain": "The keychain did not read back correctly.",
    "keystore.keychain_save_failed": "Could not save the key to the keychain: {error}",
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
