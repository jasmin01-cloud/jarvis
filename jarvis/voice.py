"""Voice hooks (optional dependencies, graceful errors).

Speech-to-text: SpeechRecognition + a microphone (PyAudio).
Text-to-speech: pyttsx3 (offline, uses OS voices).
Language comes from JARVIS_LANGUAGE (default 'bn-BD'; use 'en-US' for
English). Bengali recognition quality depends on the engine/voice installed.

Wake word: listen_for_wake_word() keeps listening in short phrases until
it hears e.g. "jarvis" / "জার্ভিস" (or the timeout passes). It is a
simple keyword spotter on recognised text, not a dedicated wake-word
engine, so it needs the microphone + SpeechRecognition installed.
"""
from __future__ import annotations

import importlib.util
import os
import re
import time
import unicodedata
from typing import Iterable

DEFAULT_WAKE_WORDS = ("jarvis", "জার্ভিস")


class VoiceError(Exception):
    pass


def language() -> str:
    return os.environ.get("JARVIS_LANGUAGE", "bn-BD")


def voice_status() -> dict[str, object]:
    has_sr = importlib.util.find_spec("speech_recognition") is not None
    return {
        "speech_recognition": has_sr,
        "pyttsx3": importlib.util.find_spec("pyttsx3") is not None,
        "pyaudio": importlib.util.find_spec("pyaudio") is not None,
        # Wake-word listening needs SpeechRecognition + a microphone.
        "wake_word": has_sr,
        "wake_words": list(DEFAULT_WAKE_WORDS),
        "language": language(),
    }


_INSTALL_HINT = (
    "ভয়েস ঐচ্ছিক সুবিধা। ইনস্টল করুন: pip install SpeechRecognition "
    "pyttsx3 PyAudio। (Voice is optional. Install with:\n"
    "  pip install SpeechRecognition pyttsx3 PyAudio\n"
    "PyAudio may need system audio libraries (Windows: usually a wheel; "
    "Linux: portaudio19-dev). Set JARVIS_LANGUAGE=bn-BD or en-US.)"
)


def _load_speech_recognition():
    try:
        import speech_recognition as sr
    except ImportError as exc:
        raise VoiceError(
            "SpeechRecognition ইনস্টল করা নেই। "
            "(SpeechRecognition is not installed.)\n" + _INSTALL_HINT) from exc
    return sr


def listen_once(timeout: int = 8) -> str:
    """Listen to the microphone once and return recognised text."""
    sr = _load_speech_recognition()
    recognizer = sr.Recognizer()
    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.5)
            audio = recognizer.listen(source, timeout=timeout)
    except Exception as exc:  # no mic / PyAudio missing
        raise VoiceError(
            f"মাইক্রোফোন পাওয়া যাচ্ছে না। (Microphone unavailable: {exc})\n"
            + _INSTALL_HINT) from exc
    try:
        return recognizer.recognize_google(audio, language=language())
    except Exception as exc:
        raise VoiceError(
            f"কথা বোঝা যায়নি। (Could not recognise speech: {exc})") from exc


# --------------------------------------------------------------------------
# Wake word
# --------------------------------------------------------------------------

def _normalise(text: str) -> str:
    # Keep letters/digits plus combining marks (Bengali vowel signs such
    # as া ি are Unicode marks, not \w, and must stay attached).
    kept = [ch if (ch.isalnum() or ch.isspace()
                   or unicodedata.category(ch).startswith("M")) else " "
            for ch in text.lower()]
    return " ".join("".join(kept).split())


def match_wake_word(text: str,
                    words: Iterable[str] = DEFAULT_WAKE_WORDS) -> str | None:
    """Return the wake word heard in *text*, or None. Pure/offline.

    Matches whole words, so "jarvison" does not trigger "jarvis";
    "Hey Jarvis, open Troyee" does.
    """
    heard = _normalise(text).split()
    for word in words:
        candidate = _normalise(word)
        if candidate and candidate in heard:
            return candidate
    return None


def command_after_wake_word(
        text: str, words: Iterable[str] = DEFAULT_WAKE_WORDS) -> str:
    """Text after the wake word, e.g. 'Jarvis, open Troyee' -> 'open
    Troyee'. Returns '' when no wake word (or nothing after it)."""
    lowered = text.lower()
    for word in words:
        match = re.search(rf"(?<!\w){re.escape(word.lower())}(?!\w)",
                          lowered)
        if match:
            return text[match.end():].strip(" ,.!?।")
    return ""


def listen_for_wake_word(words: Iterable[str] = DEFAULT_WAKE_WORDS,
                         timeout: float = 30) -> str | None:
    """Listen until a wake word is heard; return it, or None on timeout.

    Raises VoiceError (Bengali+English) when SpeechRecognition or the
    microphone is unavailable.
    """
    sr = _load_speech_recognition()
    wake_words = tuple(words) or DEFAULT_WAKE_WORDS
    recognizer = sr.Recognizer()
    deadline = time.monotonic() + max(0.0, timeout)
    try:
        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=0.5)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                try:
                    audio = recognizer.listen(
                        source, timeout=min(remaining, 5),
                        phrase_time_limit=5)
                except sr.WaitTimeoutError:
                    continue
                try:
                    heard = recognizer.recognize_google(
                        audio, language=language())
                except sr.UnknownValueError:
                    continue  # unintelligible: keep listening
                except Exception as exc:
                    raise VoiceError(
                        "কথা বোঝা যায়নি। "
                        f"(Speech recognition failed: {exc})") from exc
                matched = match_wake_word(heard, wake_words)
                if matched:
                    return matched
    except VoiceError:
        raise
    except Exception as exc:  # no mic / PyAudio missing
        raise VoiceError(
            f"মাইক্রোফোন পাওয়া যাচ্ছে না। (Microphone unavailable: {exc})\n"
            + _INSTALL_HINT) from exc


# --------------------------------------------------------------------------
# Text to speech
# --------------------------------------------------------------------------

def _pick_voice(engine, lang: str) -> bool:
    """Select an installed voice matching *lang* (e.g. 'bn', 'en-US').
    Returns True when a matching voice was set."""
    prefix = lang.lower().split("-")[0]
    try:
        voices = engine.getProperty("voices") or []
    except Exception:
        return False
    for voice in voices:
        haystack = " ".join(
            str(getattr(voice, attr, "") or "")
            for attr in ("id", "name")).lower()
        languages = getattr(voice, "languages", None) or []
        haystack += " " + " ".join(
            item.decode("utf-8", "ignore") if isinstance(item, bytes)
            else str(item) for item in languages).lower()
        if prefix in haystack:
            engine.setProperty("voice", voice.id)
            return True
    return False


def speak(text: str, rate: int | None = None,
          lang: str | None = None) -> None:
    """Speak text aloud with the OS voice (offline via pyttsx3).

    *rate*: words per minute (pyttsx3 default ~200).
    *lang*: e.g. 'bn-BD' or 'en-US'; picks a matching installed voice
    when one exists, otherwise the OS default voice is used.
    """
    if not text.strip():
        raise VoiceError("বলার মতো কিছু নেই। (Nothing to speak: empty text.)")
    try:
        import pyttsx3
    except ImportError as exc:
        raise VoiceError(
            "pyttsx3 ইনস্টল করা নেই। (pyttsx3 is not installed.)\n"
            + _INSTALL_HINT) from exc
    engine = pyttsx3.init()
    if rate is not None:
        engine.setProperty("rate", int(rate))
    _pick_voice(engine, lang or language())
    engine.say(text)
    engine.runAndWait()
