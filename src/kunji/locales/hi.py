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
    "ask.json.both": "--json या --json-schema में से सिर्फ़ एक इस्तेमाल करें, दोनों नहीं।",
    "ask.json.invalid": "{model} ने दोबारा कोशिश के बाद भी मान्य JSON नहीं दिया।",
    "ask.json.schema_unreadable": "स्कीमा फ़ाइल {path} नहीं पढ़ी जा सकी: {error}",
    "ask.json.schema_not_json": "{path} मान्य JSON नहीं है: {error}",
    "ask.json.schema_not_object": "{path} में JSON Schema ऑब्जेक्ट होना चाहिए।",
    "ask.json.schema_invalid": "{path} मान्य JSON Schema नहीं है: {error}",
    "ask.json.no_schema": "{provider} JSON Schema लागू नहीं कर सकता।",
    "ask.json.no_schema_hint": "किसी भी JSON ऑब्जेक्ट के लिए --json इस्तेमाल करें, या दूसरा प्रोवाइडर चुनें।",
    "ask.json.unsupported": (
        "{model} स्ट्रक्चर्ड JSON आउटपुट का समर्थन नहीं करता। प्रोवाइडर ने कहा: {message}"
    ),
    "ask.json.unsupported_hint": "दूसरा मॉडल या प्रोवाइडर आज़माएँ, या सामान्य `kunji ask` इस्तेमाल करें।",
    "ask.json.anthropic_object": "Anthropic को ऐसा स्कीमा चाहिए जिसका ऊपरी स्तर ऑब्जेक्ट हो।",
    "ask.json.anthropic_object_hint": 'उसे लपेटें, जैसे {{"type": "object", "properties": {{...}}}}',
    "project.using": "{name} इस्तेमाल हो रही है ({tokens} tokens)",
    "project.truncated": "{name} {kb} KB से बड़ी है; सिर्फ़ पहले {kb} KB इस्तेमाल होंगे।",
    "project.none": (
        "कोई project निर्देश लोड नहीं हुए "
        "(इस folder या git root तक के parent folder में KUNJI.md या AGENTS.md)।"
    ),
    "project.edit_note": "फ़ाइल में बदलाव अगली chat में लागू होंगे। /system इन निर्देशों को बदल देता है।",
}
