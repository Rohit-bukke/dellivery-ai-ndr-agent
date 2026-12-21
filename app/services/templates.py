"""Multilingual response templates (en, hi, hinglish, ta) enforced by backend policy."""

from __future__ import annotations

_SLOT_LABELS = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
}


def slot_label(slot: str, lang: str) -> str:
    return _SLOT_LABELS.get(lang, _SLOT_LABELS["en"]).get(slot, slot)


def greeting_message(awb: str, reason_code: str, lang: str | None) -> str:
    """Render initial NDR outreach message. Uses bilingual en/hi when language is missing."""
    if lang is None:
        return (
            f"Hi! Delivery attempt for order {awb} could not be completed. "
            "Please reply with your preferred delivery slot, corrected address, or cancellation. "
            "नमस्ते! आपके ऑर्डर की डिलीवरी नहीं हो सकी। कृपया नया समय, सही पता या कैंसल करने के लिए रिप्लाई करें। "
            "(Reply STOP to opt out.)"
        )
    if reason_code == "ADDRESS_ISSUE":
        return {
            "en": f"Hi! We could not locate the address for order {awb}. Please share house/flat number, a nearby landmark, and your 6-digit pincode. (Reply STOP to opt out.)",
            "hi": f"नमस्ते! ऑर्डर {awb} के पते में समस्या थी। कृपया मकान/फ्लैट नंबर, नजदीकी लैंडमार्क और 6 अंकों का पिनकोड भेजें। (बंद करने के लिए STOP लिखें।)",
            "hinglish": f"Hi! Order {awb} ka address locate nahi ho paya. Please house/flat number, nearby landmark aur 6-digit pincode bhej dein. (STOP likhein opt-out ke liye.)",
            "ta": f"வணக்கம்! ஆர்டர் {awb} முகவரியைக் கண்டறிய முடியவில்லை. வீட்டு எண், அருகிலுள்ள அடையாளம் மற்றும் 6 இலக்க பின்கோடை அனுப்பவும். (நிறுத்த STOP என அனுப்பவும்.)",
        }.get(lang, f"Hi! Please share the complete address and 6-digit pincode for order {awb}.")
    if reason_code == "COD_NOT_READY":
        return {
            "en": f"Hi! Delivery for COD order {awb} failed as cash was not ready. Would you like an online payment link or a new delivery slot? (Reply STOP to opt out.)",
            "hi": f"नमस्ते! COD ऑर्डर {awb} के लिए नकद उपलब्ध नहीं था। क्या आप ऑनलाइन भुगतान लिंक या नया डिलीवरी समय चाहेंगे? (बंद करने के लिए STOP लिखें।)",
            "hinglish": f"Hi! COD order {awb} ke liye cash ready nahi tha. Kya aap online payment link ya naya delivery slot chahenge? (STOP likhein opt-out ke liye.)",
            "ta": f"வணக்கம்! COD ஆர்டர் {awb}க்கு பணம் தயாராக இல்லை. ஆன்லைன் கட்டண இணைப்பா அல்லது புதிய நேரமா வேண்டும்? (நிறுத்த STOP என அனுப்பவும்.)",
        }.get(lang, f"Hi! Would you like an online payment link or a new slot for order {awb}?")
    if reason_code == "CUSTOMER_REFUSED":
        return {
            "en": f"Hi! Order {awb} was refused at delivery. Did you still want this order (or did a family member order it), or should we cancel and return it? (Reply STOP to opt out.)",
            "hi": f"नमस्ते! ऑर्डर {awb} डिलीवरी पर लेने से मना किया गया। क्या आप यह ऑर्डर चाहते हैं (शायद परिवार में किसी ने किया हो), या इसे वापस भेज दें? (STOP लिखें बंद करने के लिए।)",
            "hinglish": f"Hi! Order {awb} delivery par refuse hua hai. Kya aapko yeh chahiye (kya family mein kisi ne order kiya?), ya cancel karke wapas bhej dein? (STOP likhein opt-out ke liye.)",
            "ta": f"வணக்கம்! ஆர்டர் {awb} மறுக்கப்பட்டது. இது உங்களுக்கு வேண்டுமா (குடும்பத்தில் யாராவது ஆர்டர் செய்திருக்கலாம்), அல்லது திருப்பி அனுப்பலாமா? (STOP என அனுப்பவும்.)",
        }.get(lang, f"Hi! Please confirm if you still want order {awb} or want it returned.")
    if reason_code == "FUTURE_DELIVERY_REQUESTED":
        return {
            "en": f"Hi! We noted your request to reschedule order {awb} for a later date. Which day (today to 3 days ahead, no Sundays) and slot (morning/afternoon/evening) works best for you? (Reply STOP to opt out.)",
            "hi": f"नमस्ते! हमने ऑर्डर {awb} को बाद में डिलीवर करने का आपका अनुरोध नोट कर लिया है। कौन-सा दिन (आज से 3 दिन के भीतर, रविवार छोड़कर) और समय (सुबह/दोपहर/शाम) आपके लिए ठीक रहेगा? (बंद करने के लिए STOP लिखें।)",
            "hinglish": f"Hi! Humne order {awb} ko baad mein deliver karne ki aapki request note kar li hai. Kaun sa din (aaj se 3 din tak, Sunday nahi) aur slot (subah/dopahar/shaam) best rahega? (STOP likhein opt-out ke liye.)",
            "ta": f"வணக்கம்! ஆர்டர் {awb}ஐ பின்னர் விநியோகிக்க நீங்கள் கோரியதைக் குறித்துக்கொண்டோம். எந்த நாள் (இன்று முதல் 3 நாட்களுக்குள், ஞாயிறு தவிர) மற்றும் நேரம் (காலை/மதியம்/மாலை) வசதியாக இருக்கும்? (நிறுத்த STOP என அனுப்பவும்.)",
        }.get(lang, f"Hi! Which day (today to 3 days ahead, no Sundays) and slot should we schedule for order {awb}?")
    return {
        "en": f"Hi! We missed you on delivery of order {awb}. When should we re-attempt (today to 3 days ahead, no Sundays — morning/afternoon/evening)? (Reply STOP to opt out.)",
        "hi": f"नमस्ते! ऑर्डर {awb} की डिलीवरी के समय आपसे संपर्क नहीं हो सका। हम कब दोबारा डिलीवरी करें (आज से 3 दिन के भीतर, रविवार छोड़कर — सुबह/दोपहर/शाम)? (बंद करने के लिए STOP लिखें।)",
        "hinglish": f"Hi! Order {awb} ki delivery ke waqt aapse contact nahi ho paya. Kab re-attempt karein (aaj se 3 din tak, Sunday nahi — subah/dopahar/shaam)? (STOP likhein opt-out ke liye.)",
        "ta": f"வணக்கம்! ஆர்டர் {awb} விநியோகத்தின்போது உங்களைத் தொடர்புகொள்ள முடியவில்லை. எப்போது மீண்டும் முயற்சிக்கலாம் (3 நாட்களுக்குள், ஞாயிறு தவிர — காலை/மதியம்/மாலை)? (STOP என அனுப்பவும்.)",
    }.get(lang, f"Hi! When should we re-attempt order {awb}?")


def msg_opt_out(lang: str) -> str:
    return {
        "en": "Understood. You have been opted out and will not receive any further messages from us.",
        "hi": "समझ गए। आपको हमारी मैसेज सेवा से हटा दिया गया है। अब आपको कोई और संदेश नहीं भेजा जाएगा।",
        "hinglish": "Samajh gaye. Aapko opt-out kar diya gaya hai, ab aapko koi aur message nahi aayega.",
        "ta": "புரிந்தது. நீங்கள் பட்டியலிலிருந்து நீக்கப்பட்டீர்கள்; இனி மேலும் செய்திகள் அனுப்பப்படமாட்டாது.",
    }.get(lang, "Understood. You have been opted out and will not receive further messages.")


def msg_close_politely(lang: str) -> str:
    return {
        "en": "We are sorry for the inconvenience. We will end this chat here. If you still need help, please reach out to our operations support team.",
        "hi": "असुविधा के लिए खेद है। हम यह चैट यहीं समाप्त कर रहे हैं। सहायता के लिए कृपया हमारी सपोर्ट टीम से संपर्क करें।",
        "hinglish": "Asavidha ke liye maafi chahte hain. Hum yeh chat yahin band kar rahe hain. Madad ke liye kripya hamari support team se sampark karein.",
        "ta": "சிரமத்திற்கு வருந்துகிறோம். இந்த உரையாடலை இங்கே முடிக்கிறோம். உதவி தேவைப்பட்டால் எங்கள் ஆதரவுக் குழுவைத் தொடர்பு கொள்ளவும்.",
    }.get(lang, "Sorry for the inconvenience. Ending this chat here; please contact support if needed.")


def msg_no_promise(lang: str) -> str:
    return {
        "en": "I cannot offer or promise any refund, discount, or free delivery. However, I can schedule a fresh delivery attempt or arrange a return if you prefer.",
        "hi": "मैं कोई रिफंड, छूट या मुफ़्त डिलीवरी का वादा नहीं कर सकता। यदि आप चाहें तो मैं नई डिलीवरी शेड्यूल कर सकता हूँ या ऑर्डर वापस करने में मदद कर सकता हूँ।",
        "hinglish": "Main koi refund, discount ya free delivery promise nahi kar sakta. Agar aap chahein toh naya delivery slot set kar sakte hain ya return arrange kar sakte hain.",
        "ta": "தள்ளுபடி, பணத் திரும்பல் அல்லது இலவச விநியோகம் எதையும் நான் உறுதியளிக்க முடியாது. ஆனால் மீண்டும் விநியோகிக்க அல்லது திருப்பி அனுப்ப உதவ முடியும்.",
    }.get(lang, "I cannot promise discounts or refunds. I can arrange a re-attempt or a return instead.")


def msg_redirect(lang: str) -> str:
    return {
        "en": "I can only help with your delivery. Please share a preferred delivery slot, corrected address, online payment request, or cancellation.",
        "hi": "मैं केवल आपकी डिलीवरी में सहायता कर सकता हूँ। कृपया पसंदीदा समय, सही पता, ऑनलाइन भुगतान या कैंसल करने का विकल्प चुनें।",
        "hinglish": "Main sirf aapki delivery mein madad kar sakta hoon. Please preferred delivery slot, sahi address, online payment ya cancel option batayein.",
        "ta": "உங்கள் விநியோகத்தில் மட்டுமே என்னால் உதவ முடியும். தயவுசெய்து புதிய நேரம், சரியான முகவரி, ஆன்லைன் கட்டணம் அல்லது ரத்து விருப்பத்தைத் தெரிவிக்கவும்.",
    }.get(lang, "I can only help with your delivery. Please share how you'd like to proceed.")


def msg_reminder(awb: str, lang: str) -> str:
    return {
        "en": f"Friendly reminder: order {awb} is waiting for your delivery instructions. Please reply with a slot, address update, or cancel. (Reply STOP to opt out.)",
        "hi": f"अनुस्मारक: ऑर्डर {awb} के लिए आपके निर्देश की प्रतीक्षा है। कृपया समय, सही पता या रद्द करने के लिए उत्तर दें। (STOP लिखें बंद करने के लिए।)",
        "hinglish": f"Reminder: order {awb} ke liye aapke reply ka wait hai. Please slot, address update ya cancel batayein. (STOP likhein opt-out ke liye.)",
        "ta": f"நினைவூட்டல்: ஆர்டர் {awb} உங்கள் பதிலுக்காகக் காத்திருக்கிறது. நேரம், முகவரி அல்லது ரத்து விவரத்தை அனுப்பவும். (STOP என அனுப்பவும்.)",
    }.get(lang, f"Reminder: please reply with delivery instructions for order {awb}.")


def msg_invalid_pincode(pincode: str, lang: str) -> str:
    return {
        "en": f"The pincode '{pincode}' is invalid or currently unserviceable. Please share a valid 6-digit serviceable pincode.",
        "hi": f"पिनकोड '{pincode}' अमान्य या असर्विसेबल है। कृपया 6 अंकों का मान्य पिनकोड भेजें।",
        "hinglish": f"Pincode '{pincode}' invalid ya unserviceable hai. Please ek valid 6-digit pincode bhej dein.",
        "ta": f"பின்கோடு '{pincode}' தவறானது அல்லது சேவையில் இல்லை. சரியான 6 இலக்க பின்கோடை அனுப்பவும்.",
    }.get(lang, f"Pincode '{pincode}' is invalid or unserviceable. Please send a valid 6-digit pincode.")


def msg_missing_address_fields(missing: list[str], lang: str) -> str:
    joined = ", ".join(missing)
    return {
        "en": f"To update your address, please also share: {joined}.",
        "hi": f"पता अपडेट करने के लिए कृपया यह जानकारी भी भेजें: {joined}।",
        "hinglish": f"Address update karne ke liye please yeh details bhi bhej dein: {joined}.",
        "ta": f"முகவரியைப் புதுப்பிக்க பின்வரும் விவரங்களையும் அனுப்பவும்: {joined}.",
    }.get(lang, f"Please also share: {joined}.")


def msg_invalid_schedule(reason: str, next_date: str | None, lang: str) -> str:
    if reason == "SUNDAY_EXCLUDED":
        hint = f" Next available date: {next_date}." if next_date else ""
        return {
            "en": f"Sorry, we do not deliver on Sundays.{hint} Please choose another day (today to 3 days ahead) and slot (morning/afternoon/evening).",
            "hi": f"क्षमा करें, रविवार को डिलीवरी नहीं होती।{hint} कृपया दूसरा दिन और समय (सुबह/दोपहर/शाम) चुनें।",
            "hinglish": f"Sorry, Sunday ko delivery nahi hoti.{hint} Please koi aur din aur slot (subah/dopahar/shaam) batayein.",
            "ta": f"மன்னிக்கவும், ஞாயிற்றுக்கிழமைகளில் விநியோகம் இல்லை.{hint} வேறு நாள் மற்றும் நேரத்தைத் (காலை/மதியம்/மாலை) தேர்ந்தெடுக்கவும்.",
        }.get(lang, f"Sundays are not available.{hint} Please choose another date and slot.")
    return {
        "en": "Please pick a delivery date from today up to 3 days ahead (no Sundays) and a slot: morning, afternoon, or evening.",
        "hi": "कृपया आज से 3 दिन के भीतर (रविवार छोड़कर) कोई तारीख और समय चुनें: सुबह, दोपहर या शाम।",
        "hinglish": "Please aaj se 3 din tak (Sunday chhodkar) koi date aur slot batayein: subah, dopahar ya shaam.",
        "ta": "இன்று முதல் 3 நாட்களுக்குள் (ஞாயிறு தவிர) ஒரு நாளையும் நேரத்தையும் (காலை/மதியம்/மாலை) தேர்ந்தெடுக்கவும்.",
    }.get(lang, "Please choose a valid date (0-3 days ahead, no Sundays) and slot.")


def msg_confirm_reattempt(delivery_date: str, slot: str, lang: str) -> str:
    sl = slot_label(slot, lang)
    return {
        "en": f"Please confirm: re-attempt delivery on {delivery_date} ({sl}). Reply YES to confirm or NO to change.",
        "hi": f"कृपया पुष्टि करें: {delivery_date} ({sl}) को पुनः डिलीवरी। पुष्टि के लिए 'हाँ' या बदलने के लिए 'नहीं' लिखें।",
        "hinglish": f"Please confirm karein: re-attempt {delivery_date} ({sl}) ko. Confirm karne ke liye 'Haan sahi hai' likhein ya badalne ke liye 'Nahi'.",
        "ta": f"தயவுசெய்து உறுதிப்படுத்தவும்: {delivery_date} ({sl}) அன்று மீண்டும் விநியோகம். உறுதிசெய்ய 'ஆம்' அல்லது மாற்ற 'இல்லை' என அனுப்பவும்.",
    }.get(lang, f"Please confirm re-attempt on {delivery_date} ({slot}).")


def msg_confirm_address(line1: str, landmark: str, pincode: str, lang: str) -> str:
    return {
        "en": f"Please confirm the updated address: {line1}, near {landmark}, pincode {pincode}. Reply YES to confirm or NO to edit.",
        "hi": f"कृपया नए पते की पुष्टि करें: {line1}, {landmark} के पास, पिनकोड {pincode}। पुष्टि के लिए 'हाँ' या बदलने के लिए 'नहीं' लिखें।",
        "hinglish": f"Please confirm naya address: {line1}, {landmark} ke paas, pincode {pincode}. Confirm karne ke liye 'Haan sahi hai' likhein.",
        "ta": f"புதிய முகவரியை உறுதிப்படுத்தவும்: {line1}, {landmark} அருகில், பின்கோடு {pincode}. உறுதிசெய்ய 'ஆம்' என அனுப்பவும்.",
    }.get(lang, f"Please confirm address update with pincode {pincode}.")


def msg_confirm_prepaid(lang: str) -> str:
    return {
        "en": "Please confirm: switch this COD order to prepaid and send you an online payment link? Reply YES to confirm.",
        "hi": "कृपया पुष्टि करें: क्या हम इस COD ऑर्डर के लिए ऑनलाइन भुगतान लिंक भेज दें? पुष्टि के लिए 'हाँ' लिखें।",
        "hinglish": "Please confirm karein: kya is COD order ke liye online payment link bhej dein? Confirm karne ke liye 'Haan sahi hai' likhein.",
        "ta": "உறுதிப்படுத்தவும்: இந்த COD ஆர்டருக்கு ஆன்லைன் கட்டண இணைப்பை அனுப்பலாமா? உறுதிசெய்ய 'ஆம்' என அனுப்பவும்.",
    }.get(lang, "Please confirm sending an online payment link.")


def msg_confirm_rto(lang: str) -> str:
    return {
        "en": "Please confirm: cancel this order and return it to the sender (RTO)? Reply YES to confirm or NO if you still want it.",
        "hi": "कृपया पुष्टि करें: क्या हम इस ऑर्डर को रद्द करके वापस भेज दें (RTO)? पुष्टि के लिए 'हाँ' लिखें।",
        "hinglish": "Please confirm karein: kya is order ko cancel karke wapas bhej dein (RTO)? Confirm karne ke liye 'Haan sahi hai' likhein.",
        "ta": "உறுதிப்படுத்தவும்: இந்த ஆர்டரை ரத்து செய்து திருப்பி அனுப்பலாமா (RTO)? உறுதிசெய்ய 'ஆம்' என அனுப்பவும்.",
    }.get(lang, "Please confirm cancelling and returning this order (RTO).")


def msg_action_confirmed(action_type: str, lang: str) -> str:
    if action_type == "REATTEMPT":
        return {
            "en": "Thank you! Your re-attempt has been scheduled and confirmed with our delivery system.",
            "hi": "धन्यवाद! आपकी पुनः डिलीवरी हमारे सिस्टम में सफलतापूर्वक शेड्यूल हो गई है।",
            "hinglish": "Thank you! Aapka re-attempt hamare delivery system mein confirm ho gaya hai.",
            "ta": "நன்றி! உங்கள் மறுவிநியோகம் எங்கள் அமைப்பில் உறுதிப்படுத்தப்பட்டது.",
        }.get(lang, "Thank you! Your re-attempt is confirmed.")
    if action_type == "ADDRESS_UPDATE":
        return {
            "en": "Thank you! Your corrected address has been updated and confirmed in our delivery system.",
            "hi": "धन्यवाद! आपका नया पता सफलतापूर्वक अपडेट और पुष्टि हो गया है।",
            "hinglish": "Thank you! Aapka updated address hamare delivery system mein confirm ho gaya hai.",
            "ta": "நன்றி! உங்கள் புதிய முகவரி புதுப்பிக்கப்பட்டு உறுதிப்படுத்தப்பட்டது.",
        }.get(lang, "Thank you! Your address update is confirmed.")
    if action_type == "PREPAID_LINK":
        return {
            "en": "Thank you! Our delivery system has confirmed sending your online payment link.",
            "hi": "धन्यवाद! ऑनलाइन भुगतान लिंक भेजने की पुष्टि हो गई है।",
            "hinglish": "Thank you! Online payment link bhejne ki confirmation ho gayi hai.",
            "ta": "நன்றி! ஆன்லைன் கட்டண இணைப்பு அனுப்புவது உறுதிப்படுத்தப்பட்டது.",
        }.get(lang, "Thank you! Online payment link request is confirmed.")
    if action_type == "MARK_RTO":
        return {
            "en": "Understood. Cancellation and return (RTO) has been confirmed in our delivery system.",
            "hi": "समझ गए। आपका ऑर्डर रद्द करके वापस भेजने (RTO) की पुष्टि हो गई है।",
            "hinglish": "Samajh gaye. Order cancellation (RTO) hamare system mein confirm ho gaya hai.",
            "ta": "புரிந்தது. ஆர்டர் ரத்து மற்றும் திருப்பி அனுப்புதல் (RTO) உறுதிப்படுத்தப்பட்டது.",
        }.get(lang, "Understood. RTO is confirmed.")
    return "Thank you! Your request is confirmed."


def msg_action_pending_verification(lang: str) -> str:
    """Sent when TMS outcome is UNKNOWN (timeout / lost response) — NEVER claim success."""
    return {
        "en": "We received your confirmation, and our team is currently verifying the update with the delivery system. You will not be charged extra and we will follow up once verified.",
        "hi": "हमें आपकी पुष्टि मिल गई है। हमारी टीम डिलीवरी सिस्टम में स्थिति की जांच कर रही है; पुष्टि होने पर हम आपको सूचित करेंगे।",
        "hinglish": "Humein aapki confirmation mil gayi hai. Hamari team delivery system mein status verify kar rahi hai; confirm hone par update karenge.",
        "ta": "உங்கள் உறுதிப்படுத்தல் கிடைத்தது. எங்கள் குழு விநியோக அமைப்பில் நிலையைச் சரிபார்க்கிறது; உறுதியானதும் தெரிவிப்போம்.",
    }.get(lang, "We received your confirmation and are verifying the update with our delivery system.")


def msg_action_failed_escalated(lang: str) -> str:
    return {
        "en": "We could not complete this update automatically right now. Our operations team has been notified and will assist you shortly.",
        "hi": "अभी यह अपडेट स्वतः पूरा नहीं हो सका। हमारी ऑपरेशंस टीम को सूचित कर दिया गया है और वे शीघ्र आपसे संपर्क करेंगे।",
        "hinglish": "Abhi yeh update automatically complete nahi ho paya. Hamari operations team ko notify kar diya gaya hai, woh jaldi help karegi.",
        "ta": "இந்தப் புதுப்பிப்பைத் தானாக முடிக்க முடியவில்லை. எங்கள் செயல்பாட்டுக் குழுவுக்குத் தகவல் தெரிவிக்கப்பட்டுள்ளது.",
    }.get(lang, "Could not complete this update right now. Our operations team will follow up.")


def msg_prepaid_not_supported(lang: str) -> str:
    return {
        "en": "Online payment conversion is not enabled for this brand. Would you like to schedule a re-attempt or cancel the order?",
        "hi": "इस ब्रांड के लिए ऑनलाइन भुगतान उपलब्ध नहीं है। क्या आप पुनः डिलीवरी या ऑर्डर रद्द करना चाहेंगे?",
        "hinglish": "Is brand ke liye online payment switch available nahi hai. Kya aap re-attempt ya cancel karna chahenge?",
        "ta": "இந்த பிராண்டிற்கு ஆன்லைன் கட்டணம் இல்லை. மறுவிநியோகம் அல்லது ரத்து வேண்டுமா?",
    }.get(lang, "Prepaid switch is unavailable for this brand. Would you like a re-attempt or RTO?")


def msg_reask_slot(lang: str) -> str:
    return {
        "en": "Could you please share your preferred delivery day (today to 3 days ahead, no Sundays) and slot (morning, afternoon, or evening)?",
        "hi": "कृपया अपना पसंदीदा डिलीवरी दिन (आज से 3 दिन के भीतर, रविवार छोड़कर) और समय (सुबह, दोपहर या शाम) बताएं।",
        "hinglish": "Please apna preferred din (aaj se 3 din tak, Sunday nahi) aur slot (subah, dopahar ya shaam) batayein.",
        "ta": "தயவுசெய்து உங்களுக்கு வசதியான நாள் (3 நாட்களுக்குள், ஞாயிறு தவிர) மற்றும் நேரத்தைக் (காலை, மதியம், மாலை) கூறவும்.",
    }.get(lang, "Please share a delivery day (0-3 days, no Sundays) and slot (morning/afternoon/evening).")


def apply_tone(text: str, tone: str, lang: str) -> str:
    """Apply subtle brand tone styling without changing factual policy content."""
    normalized = (tone or "polite").strip().lower()
    if normalized == "concise":
        return text.replace("Friendly reminder: ", "").replace("Please note: ", "").strip()
    if normalized == "friendly" and lang == "en" and not text.startswith(("Hi!", "Thank you!", "Understood")):
        return f"Happy to help! {text}"
    if normalized == "professional" and lang == "en":
        return text.replace("Hi!", "Hello,").replace("!", ".")
    return text


def msg_post_resolved_followup(awb: str, outcome: str | None, lang: str) -> str:
    """Answer follow-ups after a resolved outcome WITHOUT restarting slot collection."""
    label = (outcome or "update").replace("_", " ")
    return {
        "en": f"Your request ({label}) for order {awb} is already recorded. Our delivery team will follow up as confirmed. Reply STOP if you prefer no further messages.",
        "hi": f"ऑर्डर {awb} के लिए आपका अनुरोध ({label}) पहले ही दर्ज हो चुका है। हमारी डिलीवरी टीम उसी अनुसार संपर्क करेगी।",
        "hinglish": f"Order {awb} ke liye aapki request ({label}) pehle hi record ho chuki hai. Hamari delivery team usi hisaab se follow up karegi.",
        "ta": f"ஆர்டர் {awb}க்கான உங்கள் கோரிக்கை ({label}) ஏற்கனவே பதிவு செய்யப்பட்டுள்ளது. எங்கள் குழு அதற்கேற்ப தொடரும்.",
    }.get(lang, f"Your request ({label}) for order {awb} is already recorded.")


def msg_action_not_allowed(action_type: str, allowed_actions: list[str], lang: str) -> str:
    options = ", ".join(a.replace("_", " ").lower() for a in allowed_actions) or "reattempt"
    action_label = action_type.replace("_", " ").lower()
    return {
        "en": f"Sorry, {action_label} is not enabled for this brand. Available options: {options}.",
        "hi": f"क्षमा करें, इस ब्रांड के लिए {action_label} उपलब्ध नहीं है। उपलब्ध विकल्प: {options}।",
        "hinglish": f"Sorry, is brand ke liye {action_label} allowed nahi hai. Available options: {options}.",
        "ta": f"மன்னிக்கவும், இந்த பிராண்டிற்கு {action_label} அனுமதிக்கப்படவில்லை. விருப்பங்கள்: {options}.",
    }.get(lang, f"{action_label} is not enabled for this brand. Available options: {options}.")
