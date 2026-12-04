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
    # Error cards
    "errors.try": "आज़माएँ",
    "errors.details": "ब्योरा",
    "errors.provider": "प्रोवाइडर",
    "errors.model": "वह नाम",
    "errors.auth.title": "Key स्वीकार नहीं हुई",
    "errors.auth.reason": "{name} ने आपकी API key स्वीकार नहीं की। वह ग़लत, एक्सपायर या रद्द हो सकती है।",
    "errors.notfound.title": "मॉडल नहीं मिला",
    "errors.notfound.reason": "{name} में {model} नाम का कोई मॉडल नहीं है।",
    "errors.notfound.close": "मिलते-जुलते नाम: {matches}।",
    "errors.credits.title": "क्रेडिट ख़त्म",
    "errors.credits.reason": "{name} के अनुसार इस खाते में क्रेडिट या कोटा नहीं बचा है।",
    "errors.rate.title": "रेट लिमिट पूरी हुई",
    "errors.rate.reason": "{name} आपके अनुरोध सीमित कर रहा है। थोड़ा रुककर फिर कोशिश करें।",
    "errors.rate.reason_wait": "{name} आपके अनुरोध सीमित कर रहा है। {wait} रुककर फिर कोशिश करें।",
    "errors.context.title": "बातचीत बहुत लंबी है",
    "errors.context.reason": (
        "बातचीत उस सीमा से लंबी है जो {name} इस मॉडल के लिए लेता है। आख़िरी टर्न हटाएँ, "
        "नई चैट शुरू करें, या बड़ी कॉन्टेक्स्ट विंडो वाला मॉडल चुनें।"
    ),
    "errors.timeout.title": "समय पर जवाब नहीं आया",
    "errors.timeout.reason": "{name} ने {seconds} सेकंड में जवाब नहीं दिया।",
    "errors.dns.title": "सर्वर नहीं मिला",
    "errors.dns.reason": "{name} का पता खोजा नहीं जा सका। अपना कनेक्शन जाँचें।",
    "errors.proxy.title": "प्रॉक्सी की समस्या",
    "errors.proxy.reason": "{name} से कनेक्शन प्रॉक्सी पर विफल हुआ। प्रॉक्सी सेटिंग जाँचें।",
    "errors.network.title": "कनेक्ट नहीं हो सका",
    "errors.network.reason": "{name} से कनेक्ट नहीं हो सका। अपना कनेक्शन जाँचें।",
    "errors.server.title": "प्रोवाइडर में त्रुटि",
    "errors.server.reason": "{name} की तरफ़ कोई समस्या आई। यह आमतौर पर अस्थायी होती है।",
    "errors.other.title": "अनुरोध विफल रहा",
    "errors.budget.title": "रोज़ का बजट पूरा हुआ",
    "errors.budget.reason": "आज आपने {scope} के लिए {limit} में से {spent} इस्तेमाल कर लिया है।",
    "project.using": "{name} इस्तेमाल हो रही है ({tokens} tokens)",
    "project.truncated": "{name} {kb} KB से बड़ी है; सिर्फ़ पहले {kb} KB इस्तेमाल होंगे।",
    "project.none": (
        "कोई project निर्देश लोड नहीं हुए "
        "(इस folder या git root तक के parent folder में KUNJI.md या AGENTS.md)।"
    ),
    "project.edit_note": "फ़ाइल में बदलाव अगली chat में लागू होंगे। /system इन निर्देशों को बदल देता है।",
}
