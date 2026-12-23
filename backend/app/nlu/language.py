"""Which language a customer wrote in (R-02: reply in their language and script)."""

import re

from app.models.enums import Language
from app.nlu.text import words

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_TAMIL = re.compile(r"[\u0B80-\u0BFF]")
_LATIN = re.compile(r"[A-Za-z]")
# Addresses are written in English inside Hindi/Tamil sentences, so any real
# amount of the native script decides, however many Latin letters there are.
NATIVE_SCRIPT_MIN_CHARS = 2

# Roman-script Hindi words. English look-alikes ("do", "to", "main", "hi", "band",
# "par", "log", "mat", "pe") are left out on purpose.
HINGLISH_WORDS = frozenset(
    """
    hai hain tha thi nahi nahin haan haanji ji sahi galat theek thik accha acha
    kal parso parson aaj abhi subah shaam sham dopahar dopehar raat
    karo karna karta karti karein kar sakta sakti hoon hun kya kyun kaun kab kaise kahan
    bhej bhejo bhejna bhejdo dijiye chahiye chalega wapas lunga lena jao jaiye aao
    mein ka ki ke ko se liye wala wali tum aap mera meri maine hum humko mujhe
    pagal baar dimaag khao bekaar ghar paas toh phir pehle batao jeeta bhaiya
    """.split()
)


def detect_language(text: str) -> Language | None:
    """The message's language, or None if it has no letters (e.g. just a pincode)."""
    if len(_TAMIL.findall(text)) >= NATIVE_SCRIPT_MIN_CHARS:
        return Language.TA
    if len(_DEVANAGARI.findall(text)) >= NATIVE_SCRIPT_MIN_CHARS:
        return Language.HI
    if not _LATIN.search(text):
        return None
    return Language.HINGLISH if HINGLISH_WORDS.intersection(words(text)) else Language.EN
