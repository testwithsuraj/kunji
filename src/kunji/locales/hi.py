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
    "vertex.login": "Google लॉगिन",
    "vertex.state.login": "लॉगिन",
    "vertex.src.file_missing": "{where} से दी गई सर्विस अकाउंट फ़ाइल नहीं मिली",
    "vertex.src.file": "{where} से सर्विस अकाउंट फ़ाइल",
    "vertex.src.none": "gcloud नहीं मिला और कोई सर्विस अकाउंट फ़ाइल सेट नहीं है",
    "vertex.src.gcloud": "gcloud (gcloud auth print-access-token)",
    "vertex.sa.read": "Google सर्विस अकाउंट फ़ाइल पढ़ी नहीं जा सकी।",
    "vertex.sa.read_hint": (
        "providers.vertex.credentials या GOOGLE_APPLICATION_CREDENTIALS जाँचें। ({error})"
    ),
    "vertex.sa.json": "Google सर्विस अकाउंट फ़ाइल मान्य JSON नहीं है।",
    "vertex.sa.fresh_key": "IAM & Admin > Service Accounts से नई कुंजी डाउनलोड करें।",
    "vertex.sa.not_key": "यह फ़ाइल Google सर्विस अकाउंट कुंजी नहीं है।",
    "vertex.sa.not_key_hint": (
        "इसमें type, client_email और private_key होना चाहिए। अपने "
        "लॉगिन के लिए इसे हटाएँ और चलाएँ: gcloud auth login"
    ),
    "vertex.sa.private_key": "Google सर्विस अकाउंट फ़ाइल की प्राइवेट कुंजी पढ़ी नहीं जा सकी।",
    "vertex.sa.not_rsa": "सर्विस अकाउंट की प्राइवेट कुंजी RSA कुंजी नहीं है।",
    "vertex.token.unreachable": "साइन इन के लिए Google तक नहीं पहुँचा जा सका: {detail}",
    "vertex.token.rejected": "Google ने सर्विस अकाउंट अस्वीकार कर दिया ({status})",
    "vertex.token.rejected_hint": ("जाँचें कि कुंजी सक्रिय है और अकाउंट Vertex AI इस्तेमाल कर सकता है।"),
    "vertex.gcloud.none": "Google क्रेडेंशियल नहीं मिले।",
    "vertex.gcloud.none_hint": (
        "gcloud इंस्टॉल करें और चलाएँ: gcloud auth login   (या "
        "GOOGLE_APPLICATION_CREDENTIALS को सर्विस अकाउंट फ़ाइल पर सेट "
        "करें)"
    ),
    "vertex.gcloud.run": "gcloud चलाया नहीं जा सका ({error})।",
    "vertex.gcloud.run_hint": "खुद चलाकर देखें: gcloud auth print-access-token",
    "vertex.gcloud.token": "gcloud एक्सेस टोकन नहीं दे सका",
    "vertex.gcloud.token_hint": "साइन इन करें: gcloud auth login",
    "vertex.project.unset": "Vertex AI के लिए कोई Google Cloud प्रोजेक्ट सेट नहीं है।",
    "vertex.project.unset_hint": (
        "इसे सेट करें: kunji config set providers.vertex.project <project-id>"
    ),
    "vertex.refused": "{name} ने क्रेडेंशियल अस्वीकार कर दिए ({status})",
    "vertex.refused_hint": (
        "प्रोजेक्ट जाँचें, Vertex AI API चालू हो, और अकाउंट के पास "
        "'Vertex AI User' भूमिका हो। चलाएँ: kunji doctor"
    ),
    "doctor.vertex.ok": "Vertex AI क्रेडेंशियल",
    "doctor.vertex.fail": "Vertex AI के क्रेडेंशियल नहीं हैं",
    "doctor.vertex.fix": "चलाएँ: gcloud auth login",
    "doctor.vertex.fix_file": (
        "providers.vertex.credentials / GOOGLE_APPLICATION_CREDENTIALS को ठीक करें या हटाएँ"
    ),
    "vertex.base_url.insecure": (
        "Vertex AI का base_url https होना चाहिए, वरना आपका टोकन सादे पाठ में भेजा जाएगा।"
    ),
    "vertex.base_url.insecure_hint": "https:// पता उपयोग करें या providers.vertex.base_url हटाएँ।",
    "project.using": "{name} इस्तेमाल हो रही है ({tokens} tokens)",
    "project.truncated": "{name} {kb} KB से बड़ी है; सिर्फ़ पहले {kb} KB इस्तेमाल होंगे।",
    "project.none": (
        "कोई project निर्देश लोड नहीं हुए "
        "(इस folder या git root तक के parent folder में KUNJI.md या AGENTS.md)।"
    ),
    "project.edit_note": "फ़ाइल में बदलाव अगली chat में लागू होंगे। /system इन निर्देशों को बदल देता है।",
}
