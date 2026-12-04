"""Hindi (हिन्दी) text.

Terms follow the Hindi website pages (site-src/pages/*.hi.html): "chat", "model", "provider",
"prompt" and "key" are written the way people say them, in Devanagari or in Latin script as the
site does. Commands, flags, `provider:model` names and "kunji" stay in English.

Draft: needs a review by a native speaker before it is relied on.
"""

MESSAGES: dict[str, str] = {
    "picker.hint": "(↑/↓ enter · ctrl+c वापस)",
    "home.tagline": "आपकी keys · हर मॉडल · एक टर्मिनल",
    "home.header.default_model": "डिफ़ॉल्ट मॉडल",
    "home.header.provider": "प्रोवाइडर",
    "home.header.providers": "कुल प्रोवाइडर",
    "home.header.today": "आज",
    "home.header.state": "स्थिति",
    "home.header.not_set": "सेट नहीं",
    "home.state.ready": "तैयार",
    "home.state.setup": "सेटअप",
    "home.welcome": (
        "स्वागत है! शुरू करने के लिए अपना पहला प्रोवाइडर जोड़िए। मुफ़्त विकल्प: Groq, Gemini या Ollama (लोकल)।"
    ),
    "home.menu.question": "आप क्या करना चाहेंगे?",
    "home.menu.add_provider": "प्रोवाइडर जोड़ें",
    "home.menu.add_provider_note": "यहाँ से शुरू करें",
    "home.menu.new_chat": "नई चैट शुरू करें",
    "home.menu.continue": "आख़िरी चैट जारी रखें",
    "home.menu.history": "सेव की हुई चैट खोलें",
    "home.menu.prompt": "सेव किया प्रॉम्प्ट चलाएँ",
    "home.menu.compare": "मॉडल की तुलना करें",
    "home.menu.model": "डिफ़ॉल्ट मॉडल बदलें",
    "home.menu.providers": "प्रोवाइडर और keys",
    "home.menu.usage": "इस्तेमाल और बजट",
    "home.menu.settings": "सेटिंग्स",
    "home.menu.doctor": "सेटअप जाँचें (doctor)",
    "home.menu.upgrade": "kunji अपग्रेड करें",
    "home.menu.upgrade_note": "{version} तैयार है",
    "home.menu.exit": "बाहर निकलें",
    "home.bye": "अलविदा",
    "keys.where.file": "एन्क्रिप्टेड फ़ाइल",
    "keys.remove.deleted": "कुंजी {store} से हटा दी गई",
    "keys.remove.none": "कोई संग्रहीत कुंजी नहीं",
    "keys.backend.invalid": (
        'keys.backend "keychain" या "file" होना चाहिए (मिला {value})। '
        "बदलने और अपनी कुंजियाँ ले जाने के लिए चलाएँ: kunji keys migrate --to file"
    ),
    "keys.migrate.opt_to": "कुंजियाँ कहाँ रखें: file या keychain।",
    "keys.migrate.unknown": "अज्ञात कुंजी भंडार '{to}'।",
    "keys.migrate.unknown_hint": "इस्तेमाल करें: kunji keys migrate --to file   या   --to keychain",
    "keys.migrate.already": "कुंजियाँ पहले से {store} में रखी हैं।",
    "keys.migrate.moved": "{count} कुंजियाँ {store} में ले जाई गईं",
    "keys.migrate.moved_one": "{count} कुंजी {store} में ले जाई गई",
    "keys.migrate.removed_old": "पुरानी प्रतियाँ हटा दी गईं",
    "keys.migrate.kept_old": "पुरानी प्रतियाँ हटाई नहीं जा सकीं: {names}",
    "keystore.keychain_read_failed": "कीचेन से {name} की कुंजी पढ़ी नहीं जा सकी: {error}",
    "keys.migrate.none_found": "कोई संग्रहीत कुंजी नहीं मिली",
    "keys.migrate.missing": "इनके लिए कोई संग्रहीत कुंजी नहीं: {names}",
    "keys.migrate.choose_passphrase": "पासफ़्रेज़ चुनने",
    "keys.migrate.or_set_env": "या स्क्रिप्ट के लिए {env} सेट करें",
    "doctor.keys.file_perms": "कुंजी फ़ाइल दूसरे उपयोगकर्ता भी पढ़ सकते हैं; चलाएँ: chmod 600 {path}",
    "doctor.keys.file_label": "कुंजियाँ: एन्क्रिप्टेड फ़ाइल",
    "doctor.keys.recommend_file": "कुंजियाँ एन्क्रिप्टेड फ़ाइल में रखें: kunji keys migrate --to file",
    "keystore.passphrase_needed": "एन्क्रिप्टेड कुंजी फ़ाइल के लिए पासफ़्रेज़ चाहिए।",
    "keystore.passphrase_needed_hint": "स्क्रिप्ट के लिए {env} सेट करें, या kunji को टर्मिनल में चलाएँ।",
    "keystore.prompt": "कुंजी पासफ़्रेज़: ",
    "keystore.prompt_repeat": "पासफ़्रेज़ दोबारा लिखें: ",
    "keystore.passphrase_empty": "पासफ़्रेज़ खाली है।",
    "keystore.passphrase_mismatch": "पासफ़्रेज़ मेल नहीं खाते।",
    "keystore.wrong": "पासफ़्रेज़ गलत है, या कुंजी फ़ाइल खराब है।",
    "keystore.unchanged_file": "कुछ नहीं बदला गया। फ़ाइल: {path}",
    "keystore.read_failed": "कुंजी फ़ाइल पढ़ी नहीं जा सकी: {error}",
    "keystore.bad_format": "कुंजी फ़ाइल ऐसे प्रारूप में है जिसे kunji नहीं समझता।",
    "keystore.save_failed": "कुंजी फ़ाइल सहेजी नहीं जा सकी: {error}",
    "keystore.key_empty": "API कुंजी खाली है।",
    "keystore.unknown_store": "अज्ञात कुंजी भंडार '{target}'। file या keychain इस्तेमाल करें।",
    "keystore.no_keychain": "इस सिस्टम पर कोई सुरक्षित OS कीचेन उपलब्ध नहीं है।",
    "keystore.no_keychain_migrate_hint": (
        "keys.backend = file इस्तेमाल करते रहें, या gnome-keyring या KWallet इंस्टॉल करें।"
    ),
    "keystore.readback_file": "एन्क्रिप्टेड फ़ाइल सही ढंग से वापस नहीं पढ़ी गई; कुछ नहीं हटाया गया।",
    "keystore.readback_keychain": "कीचेन सही ढंग से वापस नहीं पढ़ा गया।",
    "keystore.keychain_save_failed": "कुंजी कीचेन में सहेजी नहीं जा सकी: {error}",
    "project.using": "{name} इस्तेमाल हो रही है ({tokens} tokens)",
    "project.truncated": "{name} {kb} KB से बड़ी है; सिर्फ़ पहले {kb} KB इस्तेमाल होंगे।",
    "project.none": (
        "कोई project निर्देश लोड नहीं हुए "
        "(इस folder या git root तक के parent folder में KUNJI.md या AGENTS.md)।"
    ),
    "project.edit_note": "फ़ाइल में बदलाव अगली chat में लागू होंगे। /system इन निर्देशों को बदल देता है।",
}
