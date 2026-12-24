/**
 * Every word the chat page shows, in the four conversation languages. The bot's
 * own messages come from the backend (app/workflows/replies.py); these are only
 * the page around them. Hindi in Devanagari, Hinglish in Roman script.
 */

import type { ChatLanguage } from "@/lib/chat/types";

export interface ChatCopy {
  aboutOrder: (brand: string) => string;
  statusBot: string;
  statusDesk: string;
  statusClosed: string;
  deskName: string;
  placeholder: string;
  send: string;
  typing: string;
  sending: string;
  notSent: string;
  retry: string;
  tooFast: string;
  tooLong: string;
  offline: string;
  loading: string;
  notFoundTitle: string;
  notFoundBody: string;
  expiredTitle: string;
  expiredBody: string;
}

const COPY: Record<ChatLanguage, ChatCopy> = {
  en: {
    aboutOrder: (brand) => `About your ${brand} order`,
    statusBot: "Our assistant replies here",
    statusDesk: "A person from our team is replying",
    statusClosed: "This chat has ended",
    deskName: "Dellivery support",
    placeholder: "Type a message",
    send: "Send",
    typing: "Typing…",
    sending: "Sending…",
    notSent: "Not sent.",
    retry: "Try again",
    tooFast: "You're sending messages quickly. Wait a moment, then try again.",
    tooLong: "This message is too long. Keep it under 1000 characters.",
    offline: "Can't reach us right now. We'll keep trying.",
    loading: "Opening your chat…",
    notFoundTitle: "This chat link doesn't work",
    notFoundBody: "Open the full link from our message. If it still doesn't work, contact Dellivery support.",
    expiredTitle: "This chat link has expired",
    expiredBody: "For help with your delivery, contact Dellivery support.",
  },
  hi: {
    aboutOrder: (brand) => `आपके ${brand} ऑर्डर के बारे में`,
    statusBot: "हमारा सहायक यहाँ जवाब देता है",
    statusDesk: "हमारी टीम का एक सदस्य जवाब दे रहा है",
    statusClosed: "यह चैट समाप्त हो गई है",
    deskName: "Dellivery सहायता",
    placeholder: "संदेश लिखें",
    send: "भेजें",
    typing: "लिख रहा है…",
    sending: "भेजा जा रहा है…",
    notSent: "नहीं भेजा गया।",
    retry: "फिर से भेजें",
    tooFast: "आप बहुत जल्दी संदेश भेज रहे हैं। थोड़ा रुककर फिर भेजें।",
    tooLong: "यह संदेश बहुत लंबा है। 1000 अक्षरों से कम रखें।",
    offline: "अभी हमसे संपर्क नहीं हो पा रहा। हम कोशिश करते रहेंगे।",
    loading: "आपकी चैट खुल रही है…",
    notFoundTitle: "यह चैट लिंक काम नहीं कर रहा",
    notFoundBody: "हमारे संदेश का पूरा लिंक खोलें। फिर भी काम न करे तो Dellivery सहायता से संपर्क करें।",
    expiredTitle: "इस चैट लिंक की समय-सीमा समाप्त हो गई है",
    expiredBody: "अपनी डिलीवरी में मदद के लिए Dellivery सहायता से संपर्क करें।",
  },
  hinglish: {
    aboutOrder: (brand) => `Aapke ${brand} order ke baare mein`,
    statusBot: "Hamara assistant yahan jawab deta hai",
    statusDesk: "Hamari team ka ek member jawab de raha hai",
    statusClosed: "Yeh chat khatam ho gayi hai",
    deskName: "Dellivery support",
    placeholder: "Message likhiye",
    send: "Bhejiye",
    typing: "Likh raha hai…",
    sending: "Bheja ja raha hai…",
    notSent: "Nahin gaya.",
    retry: "Phir se bhejiye",
    tooFast: "Aap bahut jaldi message bhej rahe hain. Thoda rukkar phir bhejiye.",
    tooLong: "Yeh message bahut lamba hai. 1000 characters se kam rakhiye.",
    offline: "Abhi humse connect nahin ho pa raha. Hum koshish karte rahenge.",
    loading: "Aapki chat khul rahi hai…",
    notFoundTitle: "Yeh chat link kaam nahin kar raha",
    notFoundBody: "Hamare message ka poora link kholiye. Phir bhi na chale to Dellivery support se baat kijiye.",
    expiredTitle: "Is chat link ka samay khatam ho gaya hai",
    expiredBody: "Apni delivery mein madad ke liye Dellivery support se baat kijiye.",
  },
  ta: {
    aboutOrder: (brand) => `உங்கள் ${brand} ஆர்டர் பற்றி`,
    statusBot: "எங்கள் உதவியாளர் இங்கே பதில் அளிக்கும்",
    statusDesk: "எங்கள் குழுவைச் சேர்ந்த ஒருவர் பதில் அளிக்கிறார்",
    statusClosed: "இந்த உரையாடல் முடிந்தது",
    deskName: "Dellivery உதவி",
    placeholder: "செய்தியை எழுதுங்கள்",
    send: "அனுப்பு",
    typing: "தட்டச்சு செய்கிறது…",
    sending: "அனுப்பப்படுகிறது…",
    notSent: "அனுப்பப்படவில்லை.",
    retry: "மீண்டும் அனுப்பு",
    tooFast: "நீங்கள் மிக வேகமாக செய்திகளை அனுப்புகிறீர்கள். சிறிது நேரம் கழித்து மீண்டும் முயலவும்.",
    tooLong: "இந்தச் செய்தி மிக நீளமாக உள்ளது. 1000 எழுத்துகளுக்குள் வைக்கவும்.",
    offline: "இப்போது எங்களை அணுக முடியவில்லை. தொடர்ந்து முயற்சிக்கிறோம்.",
    loading: "உங்கள் உரையாடல் திறக்கிறது…",
    notFoundTitle: "இந்த உரையாடல் இணைப்பு வேலை செய்யவில்லை",
    notFoundBody: "எங்கள் செய்தியில் உள்ள முழு இணைப்பைத் திறக்கவும். அப்போதும் வேலை செய்யவில்லை என்றால் Dellivery உதவியைத் தொடர்பு கொள்ளவும்.",
    expiredTitle: "இந்த உரையாடல் இணைப்பின் காலம் முடிந்தது",
    expiredBody: "உங்கள் டெலிவரி பற்றிய உதவிக்கு Dellivery உதவியைத் தொடர்பு கொள்ளவும்.",
  },
};

export function chatCopy(language: ChatLanguage): ChatCopy {
  return COPY[language];
}

/** Before the conversation loads (or when the link is bad) all we know is the browser's language. */
export function languageFromBrowser(languages: readonly string[]): ChatLanguage {
  const primary = languages[0]?.toLowerCase().split("-")[0];
  if (primary === "hi") return "hi";
  if (primary === "ta") return "ta";
  return "en";
}

const LOCALES: Record<ChatLanguage, string> = {
  en: "en-IN",
  hi: "hi-IN",
  hinglish: "en-IN",
  ta: "ta-IN",
};

/** For dates and times. Hinglish has no locale of its own; its numbers read as Indian English. */
export function localeFor(language: ChatLanguage): string {
  return LOCALES[language];
}

const HTML_LANGS: Record<ChatLanguage, string> = {
  en: "en",
  hi: "hi",
  hinglish: "hi-Latn",
  ta: "ta",
};

/** For the `lang` attribute: screen readers pick their voice from it. */
export function htmlLangFor(language: ChatLanguage): string {
  return HTML_LANGS[language];
}
