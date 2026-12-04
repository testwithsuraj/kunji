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
    # kunji providers scan
    "scan.first_run": "इस कंप्यूटर पर स्थानीय मॉडल सर्वर खोजें (Ollama, LM Studio, …)?",
    "scan.start": "इस कंप्यूटर पर मॉडल सर्वर खोज रहे हैं (कुछ भी बाहर नहीं जाता)…",
    "scan.none": "कोई स्थानीय मॉडल सर्वर नहीं मिला।",
    "scan.none_hint": "कोई सर्वर (जैसे Ollama या LM Studio) चालू करें और फिर से स्कैन चलाएँ।",
    "scan.title": "स्थानीय सर्वर",
    "scan.col.server": "सर्वर",
    "scan.col.port": "पोर्ट",
    "scan.col.models": "मॉडल",
    "scan.col.status": "स्थिति",
    "scan.state.saved": "{id} के रूप में पहले से जुड़ा है",
    "scan.state.new": "नया",
    "scan.save_hint": "  इन्हें सहेजें: kunji providers scan --yes",
    "scan.ask": "{name} को प्रदाता के रूप में सहेजें?",
    "scan.saved": "{name} सहेजा गया",
    "scan.next": "इस्तेमाल करें: {id}:<model>",
    "project.using": "{name} इस्तेमाल हो रही है ({tokens} tokens)",
    "project.truncated": "{name} {kb} KB से बड़ी है; सिर्फ़ पहले {kb} KB इस्तेमाल होंगे।",
    "project.none": (
        "कोई project निर्देश लोड नहीं हुए "
        "(इस folder या git root तक के parent folder में KUNJI.md या AGENTS.md)।"
    ),
    "project.edit_note": "फ़ाइल में बदलाव अगली chat में लागू होंगे। /system इन निर्देशों को बदल देता है।",
}
