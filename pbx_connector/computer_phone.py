"""A phone made of your computer: the API's text is spoken through the speakers,
and you answer into the microphone. For testing on a PC only, never on FreePBX.

Same five methods as fake_phone.py and the future Asterisk phone (see call_runner.py).
  say      Grok's Ara, in English and Spanish (xAI, online, fake test patient only; uses
           XAI_API_KEY from backend/.env). With a database (real patients) English uses Eva,
           a Windows voice (run register_eva.ps1 once per PC), and Spanish Kokoro's Dora
           (offline; downloaded once into voices/kokoro/, ignored by Git). Without internet:
           Kokoro, then Windows' voices.
           To change the voice: VOICE_EN / VOICE_ES (see VOICE below).
  listen   records until you stop talking, then Whisper turns it into text, on this PC
           (offline: nothing you say leaves the computer).
  Say "hang up" (or Ctrl+C) = you hang up.

Needs the "voice" packages: see run_computer_call.py. Those are for the PC only; the
FreePBX side stays plain Python.
"""
import os
from pathlib import Path

from call_runner import PatientHungUp

KOKORO_DIR = Path(__file__).resolve().parent / "voices" / "kokoro"
KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")  # about 350 MB together, downloaded once
# The voice per language. A name with "_" is a Kokoro voice: af_heart, af_bella, af_nicole,
# af_sky, af_sarah, af_nova (English), ef_dora (Spanish). Anything else is a Windows voice
# found by name, e.g. "eva" or "zira". A name ending in "Neural" is a Microsoft online voice,
# e.g. en-US-AvaNeural, en-US-JennyNeural: it sends the text to Microsoft's free service
# (no BAA), so it's used only for the fake call (OMNI_DB_URL empty), otherwise Eva.
# "grok:<voice>" is a Grok voice from xAI (ara, eve, luna...; samples in voices/samples/grok/):
# one voice for both languages. Like the Microsoft voices, it hears the patient's name and
# appointment, so it's used only for the fake call; with a database: Eva / Dora.
VOICE = {"en": os.getenv("VOICE_EN", "grok:ara"), "es": os.getenv("VOICE_ES", "grok:ara")}
GROK_TTS_URL = "https://api.x.ai/v1/tts"
ONLINE_RATE = 24000          # the online voices' audio is 24 kHz
KOKORO_DEFAULT = {"en": "af_heart", "es": "ef_dora"}
# Extra Windows voices registered for this user only (register_eva.ps1 puts Eva here).
USER_VOICES = r"HKEY_CURRENT_USER\SOFTWARE\OmniConnect\Voices"
KOKORO_LANG = {"en": "en-us", "es": "es"}
KOKORO_SPEED = float(os.getenv("KOKORO_SPEED", "1.0"))  # 0.9 = a little slower

SAMPLE_RATE = 16000          # what Whisper expects
BLOCK_SECONDS = 0.03         # loudness is measured every 30 ms
MIN_LEVEL = 0.01             # the quietest level that counts as speech, even in a silent room
MAX_LEVEL = 0.05             # a normal voice is always loud enough, even in a noisy room
END_SILENCE_SECONDS = 0.7    # this much quiet after speaking = you've finished
EPS = 1e-6                   # 10 x 0.1 s adds up to 0.9999..., so compare with a little slack
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "base")  # 3x faster than "small" (0.4 s vs 1.3 s here); "small" understands a bit better
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")  # a harmless Windows warning when downloading
import logging  # noqa: E402
logging.getLogger("httpx").setLevel(logging.WARNING)  # its "200 OK" lines covered the "Press Enter" prompt


# ---------- Pure helpers (tested without a microphone or speakers) ----------

class Endpointer:
    """Decides, block by block, whether the patient is still talking.
    feed(level) returns "waiting", "speaking", "no_speech" or "done"."""

    def __init__(self, threshold, max_silence_seconds, max_speech_seconds,
                 block_seconds=BLOCK_SECONDS, end_silence_seconds=END_SILENCE_SECONDS, start_blocks=3):
        self.threshold = threshold
        self.block = block_seconds
        self.max_wait = max_silence_seconds
        self.max_speech = max_speech_seconds
        self.end_silence = end_silence_seconds
        self.start_blocks = start_blocks  # a few loud blocks in a row, so a click doesn't count
        self.waited = 0.0
        self.loud_run = 0
        self.started = False
        self.spoken = 0.0
        self.quiet = 0.0

    def feed(self, level):
        loud = level >= self.threshold
        if not self.started:
            self.waited += self.block
            self.loud_run = self.loud_run + 1 if loud else 0
            if self.loud_run >= self.start_blocks:
                self.started = True
                return "speaking"
            return "no_speech" if self.waited >= self.max_wait - EPS else "waiting"
        self.spoken += self.block
        self.quiet = 0.0 if loud else self.quiet + self.block
        if self.quiet >= self.end_silence - EPS or self.spoken >= self.max_speech - EPS:
            return "done"
        return "speaking"


def is_language(lcid_hex, lang):
    """Windows gives a voice's language as hex, e.g. "409" = en-US, "540A" = es-US.
    The last 10 bits are the language itself: 0x09 English, 0x0A Spanish."""
    try:
        primary = int(lcid_hex.split(";")[0], 16) & 0x3FF
    except ValueError:
        return False
    return primary == (0x0A if lang == "es" else 0x09)


def pick_voice(voices, lang):
    """voices: (name, lcid_hex) pairs. Prefers US English / US Spanish, then any of that language."""
    preferred = "540A" if lang == "es" else "409"
    matches = [v for v in voices if is_language(v[1], lang)]
    exact = [v for v in matches if v[1].split(";")[0].upper() == preferred]
    return (exact or matches or [None])[0]


def means_hang_up(heard):
    """Saying "hang up" ends the test call (a real patient just hangs up the phone)."""
    words = "".join(ch if ch.isalpha() or ch == " " else " " for ch in heard.lower()).split()
    return " ".join(words) in ("hang up", "hangup", "colgar", "cuelga")


# English voices say some names wrong; this spelling is used for the sound only (the
# printed text keeps the real name). Real calls: an Azure pronunciation list on the PBX.
PRONOUNCE_EN = {"Refuah": "Refooah"}


def pronounce(text, lang):
    """The text with names respelled so the voice says them right (English only)."""
    if lang == "en":
        for word, sound in PRONOUNCE_EN.items():
            text = text.replace(word, sound)
    return text


def split_sentences(text):
    """ "Sure. Test has... 9:15 AM. Can you make it?" -> one piece per sentence ("Dr." stays put)."""
    import re
    pieces = re.split(r"(?<=[.?!])\s+(?=[A-ZÂ¿Â¡])", text.strip())
    out = []
    for piece in pieces:
        if out and re.search(r"\b(Dr|Mr|Mrs|Ms|Sr|Sra)\.$", out[-1]):
            out[-1] += " " + piece
        else:
            out.append(piece)
    return [p for p in out if p]


def trim_silence(audio, rate, pause_seconds=0.25):
    """Cut the silence the online voice adds around each sentence; keep a short natural pause."""
    import numpy as np
    loud = np.flatnonzero(np.abs(audio) > 0.01)
    if len(loud) == 0:
        return audio
    pause = int(rate * pause_seconds)
    return np.concatenate([audio[loud[0]:loud[-1] + 1], np.zeros(pause, dtype=audio.dtype)])


def louder(audio, target=0.8):
    """Turn a quiet answer up (over Remote Desktop the microphone peaks at only 5-10%),
    so the speech-to-text model hears the words clearly. Near-silence is left alone."""
    import numpy as np
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    if peak < MIN_LEVEL or peak >= target:
        return audio
    return (audio * (target / peak)).astype("float32")


def speech_threshold(noise_levels):
    """How loud counts as speech: 3 x the room's usual noise (the median, so one leftover word
    from the speakers doesn't count), never below MIN_LEVEL or above MAX_LEVEL."""
    levels = sorted(noise_levels)
    median = levels[len(levels) // 2]
    return min(MAX_LEVEL, max(MIN_LEVEL, 3 * median))


def online_voice_allowed(env=None):
    """Online voices hear the patient's name, so only for the fake call: the API has no database."""
    if env is None:
        from run_fake_call import read_env
        env = read_env(Path(__file__).resolve().parent.parent / "backend" / ".env")
    return not (os.getenv("OMNI_DB_URL") or env.get("OMNI_DB_URL"))


_grok_http = None


def grok_http():
    """One connection to xAI, reused: setting up a new one takes longer than the speech itself."""
    global _grok_http
    if _grok_http is None:
        import httpx
        _grok_http = httpx.Client()
    return _grok_http


_speech_end = 0.0      # when the voice's last word ended, as the computer counts it (time.monotonic())
# Over Remote Desktop the sound really comes out of the speakers, and back into the microphone,
# about 1 second after the computer thinks it played it (measured with beeps: +0.7 to +1.1 s).
# The phone measures this delay on every sentence it says (echo_delay below); until it has a
# measurement (or with a headset, when there's no echo to measure) it uses this:
ECHO_SECONDS = 0.2
ECHO_MARGIN = 0.25     # a little extra after the measured echo: the voice fades out of the room
_echo_delay = None     # the last measured delay, in seconds
_last_play = None      # (time the last piece's sound started, its loudness every BLOCK_SECONDS)
_last_said = ""        # what the voice said last, to spot it coming back into the microphone


def loudness_steps(audio, rate, block_seconds=BLOCK_SECONDS):
    """The audio's loudness every block_seconds (to compare the voice with the microphone)."""
    import numpy as np
    audio = np.asarray(audio, dtype="float32").reshape(-1)
    step = max(1, int(rate * block_seconds))
    count = len(audio) // step
    if count == 0:
        return np.zeros(0, dtype="float32")
    return np.sqrt(np.mean(audio[:count * step].reshape(count, step) ** 2, axis=1))


def echo_delay(played, heard, block_seconds=BLOCK_SECONDS, max_delay=2.5, min_overlap=1.0, min_match=0.5):
    """How many seconds after the voice played its sound came back into the microphone.
    played: the voice's loudness steps; heard: the microphone's loudness steps from the same
    start time. Slides one over the other and picks the best match. Returns None if nothing
    matches well (no echo, e.g. a headset), or the piece is too short to tell."""
    import numpy as np
    played, heard = np.asarray(played, dtype="float64"), np.asarray(heard, dtype="float64")
    need = int(min_overlap / block_seconds)
    best, best_lag = min_match, None
    for lag in range(0, int(max_delay / block_seconds) + 1):
        n = min(len(played), len(heard) - lag)
        if n < need:
            break
        a, b = played[:n], heard[lag:lag + n]
        if a.std() < 1e-6 or b.std() < 1e-6:
            continue
        match = float(np.corrcoef(a, b)[0, 1])
        if match > best:
            best, best_lag = match, lag
    return None if best_lag is None else best_lag * block_seconds


def _words(text):
    import re
    return re.findall(r"[\w']+", text.lower())


def _same_word(a, b):
    """Whisper sometimes adds an ending ("rescheduled" for "reschedule"): count it as the same word."""
    return a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def remove_echo(heard, said):
    """A backup for when the echo still gets in: if what was heard starts with the end of
    what the voice just said ("...cancel, or reschedule"), drop those words. At least 2 words
    must match, so a real one-word answer like "reschedule" or "no" is kept.
    Returns what is left ("" if it was only echo)."""
    heard_words, said_words = _words(heard), _words(said)
    for k in range(min(len(heard_words), len(said_words)), 1, -1):
        if all(_same_word(h, s) for h, s in zip(heard_words[:k], said_words[-k:])):
            return " ".join(heard_words[k:])
    return heard


ANSWERS_DIR = Path(__file__).resolve().parent / "voices" / "answers"  # ignored by Git
KEEP_ANSWERS = 40


def save_answer(audio):
    """Keep what the microphone heard (your own voice, test calls only) as
    answer_<date>_<time>.wav, so a misheard answer can be checked later. The last 40 are kept."""
    import time
    import wave
    import numpy as np
    ANSWERS_DIR.mkdir(parents=True, exist_ok=True)
    for old in sorted(ANSWERS_DIR.glob("answer_*.wav"))[:-(KEEP_ANSWERS - 1)]:
        old.unlink()
    path = ANSWERS_DIR / ("answer_%s.wav" % time.strftime("%Y%m%d_%H%M%S"))
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes((np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes())
    print("[saved] voices/answers/%s" % path.name)


def xai_key():
    """The Grok key from backend/.env (never printed)."""
    from run_fake_call import read_env
    return os.getenv("XAI_API_KEY") or read_env(
        Path(__file__).resolve().parent.parent / "backend" / ".env").get("XAI_API_KEY", "")


def lang_key(language):
    return "es" if (language or "").lower().startswith("es") else "en"


class Mic:
    """The microphone, opened once for the whole call. Over Remote Desktop a freshly opened
    microphone delivers nothing for about 1 second, so opening it for each answer made you
    wait. It also remembers the last few seconds, so listening can reach back to just after
    the voice's last word: an answer that starts right away isn't cut off."""

    def __init__(self):
        import collections
        import queue
        import threading
        import sounddevice as sd
        self.block = int(SAMPLE_RATE * BLOCK_SECONDS)
        self.blocks = queue.Queue()
        # (time, block) for the last 20 s: long enough to hold a whole sentence of the voice and
        # its echo (to measure the delay), and to reach back for an answer that started early.
        self.recent = collections.deque(maxlen=int(20 / BLOCK_SECONDS))
        self.lock = threading.Lock()
        self.on = False
        self.since = 0.0
        self.last_time = 0.0  # when the last block handed out by read() arrived
        self.sd = sd
        self._open()

    def _open(self):
        self.stream = self.sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                                          blocksize=self.block, callback=self._keep)
        self.stream.start()

    def reopen(self):
        """The microphone went quiet (Remote Desktop dropped it, or a headset was switched):
        close it, look for the microphones again, and open the current one."""
        try:
            self.stream.stop()
            self.stream.close()
        except Exception:
            pass
        try:
            self.sd._terminate()  # forget the old device list...
            self.sd._initialize()  # ...and find the microphones again
        except Exception:
            pass
        self._open()

    def _keep(self, indata, frames, time_info, status):
        import time
        block, now = indata[:, 0].copy(), time.monotonic()
        with self.lock:
            self.recent.append((now, block))
            if self.on and now >= self.since:
                self.blocks.put((now, block))

    def start(self, since=None):
        """Listen from now, or from `since`: a time.monotonic() moment in the last 20 seconds
        (reach back), or a moment that hasn't come yet (wait for the echo to pass)."""
        import time
        with self.lock:
            while not self.blocks.empty():
                self.blocks.get_nowait()
            self.since = since if since is not None else time.monotonic()
            for when, block in self.recent:
                if when >= self.since:
                    self.blocks.put((when, block))
            self.on = True

    def read(self):
        """The next piece of sound, or None if the microphone sent nothing for 3 seconds."""
        import queue
        try:
            self.last_time, block = self.blocks.get(timeout=3)
        except queue.Empty:
            return None
        return block

    def levels_since(self, start):
        """The microphone's loudness every BLOCK_SECONDS from `start` until now (for echo_delay)."""
        import numpy as np
        with self.lock:
            pieces = [(when, block) for when, block in self.recent if when >= start]
        if not pieces:
            return np.zeros(0, dtype="float32")
        levels = np.zeros(int((pieces[-1][0] - start) / BLOCK_SECONDS) + 1, dtype="float32")
        for when, block in pieces:
            levels[int((when - start) / BLOCK_SECONDS)] = float(np.sqrt(np.mean(block ** 2)))
        return levels

    def stop(self):
        self.on = False


# ---------- The phone ----------

class ComputerPhone:
    def __init__(self):
        import win32com.client  # Windows' speech engine (SAPI)

        self.speaker = win32com.client.Dispatch("SAPI.SpVoice")
        self.tokens = {}  # name -> voice token
        for token in self.speaker.GetVoices():
            self.tokens[token.GetDescription()] = token
        # The newer Windows voices live in a second list, and Eva in our own (register_eva.ps1).
        for place in (r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices", USER_VOICES):
            category = win32com.client.Dispatch("SAPI.SpObjectTokenCategory")
            try:
                category.SetId(place, False)
                for token in category.EnumerateTokens():
                    self.tokens.setdefault(token.GetDescription(), token)
            except Exception:
                pass  # e.g. Eva not registered on this PC
        voices = [(name, token.GetAttribute("Language")) for name, token in self.tokens.items()]
        self.voice = {lang: pick_voice(voices, lang) for lang in ("en", "es")}

        self.kokoro = self._load_kokoro()
        # Per language: ("windows", voice name) or ("kokoro", Kokoro voice).
        self.engine = {}
        for lang, label in (("en", "English"), ("es", "Spanish")):
            wanted = VOICE[lang]
            if wanted.startswith("grok:"):
                if online_voice_allowed() and xai_key():
                    self.engine[lang] = ("grok", wanted[len("grok:"):])
                    print("[voice] %s: Grok %s (fake test patient only)" % (label, self.engine[lang][1]))
                    continue
                print("[voice] Grok %s: %s, so using %s." % (
                    wanted[len("grok:"):], "no XAI_API_KEY in backend/.env" if not xai_key()
                    else "the API has a database (real patients)", "Eva" if lang == "en" else "Dora"))
                wanted = "eva" if lang == "en" else KOKORO_DEFAULT[lang]
            if wanted.endswith("Neural"):
                if online_voice_allowed():
                    self.engine[lang] = ("online", wanted)
                    print("[voice] %s: %s (Microsoft online; fake test patient only)" % (label, wanted))
                    continue
                print("[voice] %s is online and the API has a database (real patients): using Eva." % wanted)
                wanted = "eva"
            windows = None if "_" in wanted else next(
                (name for name in self.tokens if wanted.lower() in name.lower()), None)
            if windows:
                self.engine[lang] = ("windows", windows)
            elif self.kokoro:
                if "_" not in wanted:
                    print("[voice] %s isn't on this PC%s." % (wanted, " (run register_eva.ps1)"
                                                             if wanted.lower() == "eva" else ""))
                self.engine[lang] = ("kokoro", wanted if "_" in wanted else KOKORO_DEFAULT[lang])
            else:
                backup = self.voice[lang] or self.voice["en"]
                self.engine[lang] = ("windows", backup[0] if backup else None)
            print("[voice] %s: %s (%s)" % (label, self.engine[lang][1], self.engine[lang][0]))

        self.mic = Mic()
        self.threshold = self._measure_room()

        # Whisper loads in the background (up to ~30 s the first time on this PC), so the call
        # can start talking right away; listen() waits for it only if it isn't ready yet.
        import threading
        self._model = None
        self._model_error = None
        self._loader = threading.Thread(target=self._load_whisper, daemon=True)
        self._loader.start()
        for lang, (engine, name) in self.engine.items():  # an online voice's first request is slow: do it now
            if engine in ("online", "grok"):
                threading.Thread(target=self._warm_up, args=(engine, name, lang), daemon=True).start()

    def _measure_room(self):
        """How loud the room is, measured once at the start (before anyone talks)."""
        import numpy as np
        try:
            self.mic.start()
            levels = [float(np.sqrt(np.mean(self.mic.read() ** 2))) for _ in range(15)]
            return speech_threshold(levels)
        except Exception:
            return MIN_LEVEL * 2  # a middle value
        finally:
            self.mic.stop()

    def _warm_up(self, engine, voice, lang):
        try:
            self._fetcher(engine, lang)("Hi.", voice)
        except Exception:
            pass  # say() will notice and fall back

    def _load_whisper(self):
        from faster_whisper import WhisperModel
        try:
            try:  # already downloaded: skip the online check (it can take many seconds)
                self._model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8",
                                           local_files_only=True)
            except Exception:
                print("\n[speech-to-text] Downloading Whisper '%s' (once, a few hundred MB)..." % WHISPER_MODEL)
                self._model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
        except Exception as error:
            self._model_error = error

    @property
    def model(self):
        if self._model is None:
            if self._loader.is_alive():
                print("[speech-to-text] Still loading Whisper, one moment...")
            self._loader.join()
            if self._model_error:
                raise self._model_error
        return self._model

    @staticmethod
    def _load_kokoro():
        """The Kokoro voices, downloaded into voices/kokoro/ the first time. None if they can't load."""
        try:
            from urllib.request import urlretrieve
            from kokoro_onnx import Kokoro
            KOKORO_DIR.mkdir(parents=True, exist_ok=True)
            for name in KOKORO_FILES:
                if not (KOKORO_DIR / name).exists():
                    print("[voice] Downloading %s (once)..." % name)
                    urlretrieve(KOKORO_URL + name, str(KOKORO_DIR / (name + ".part")))
                    (KOKORO_DIR / (name + ".part")).rename(KOKORO_DIR / name)
            return Kokoro(*(str(KOKORO_DIR / name) for name in KOKORO_FILES))
        except Exception as error:
            print("[voice] Couldn't load Kokoro (%s)." % type(error).__name__)
            return None

    def dial(self, number):
        print("\n[phone] Calling the test patient...")
        choice = input("Press Enter to answer (v = voicemail, n = no answer, b = busy): ")
        return {"v": "voicemail", "n": "no_answer", "b": "busy"}.get(choice.strip().lower()[:1], "answered")

    def say(self, text, language):
        if not text:
            return
        print("\n[%s voice] %s" % (language, text))
        global _last_said
        _last_said = text
        lang = lang_key(language)
        text = pronounce(text, lang)
        engine, name = self.engine[lang]
        if engine in ("online", "grok"):
            try:
                # Fetch all sentences at once and start with the first: no wait for the whole reply.
                from concurrent.futures import ThreadPoolExecutor
                fetch = self._fetcher(engine, lang)
                with ThreadPoolExecutor(max_workers=4) as pool:
                    parts = [pool.submit(fetch, s, name) for s in split_sentences(text)]
                    # Each start of the speakers costs ~0.3 s over Remote Desktop: the first
                    # sentence right away, then the rest (fetched meanwhile) in one piece.
                    import numpy as np
                    self._play(parts[0].result(), ONLINE_RATE)
                    if len(parts) > 1:
                        self._play(np.concatenate([part.result() for part in parts[1:]]), ONLINE_RATE)
                return
            except PatientHungUp:
                raise
            except Exception as error:  # e.g. no internet: say it with an offline voice instead
                print("[voice] The online voice failed (%s); using %s." % (type(error).__name__,
                      "Kokoro" if self.kokoro else "a Windows voice"))
                engine, name = ("kokoro", KOKORO_DEFAULT[lang]) if self.kokoro else ("windows", None)
                self.engine[lang] = (engine, name)
        if engine == "kokoro":
            try:
                audio, rate = self.kokoro.create(text, voice=name, speed=KOKORO_SPEED, lang=KOKORO_LANG[lang])
            except KeyboardInterrupt:
                raise PatientHungUp()
            self._play(audio, rate)
            return
        if name:
            try:
                self.speaker.Voice = self.tokens[name]
            except Exception:
                pass  # keep the current voice rather than fail the call
        self.speaker.Speak(text, 1)  # 1 = start speaking and return at once
        try:
            while not self.speaker.WaitUntilDone(100):  # short waits, so Ctrl+C gets through
                pass
            global _speech_end, _last_play
            import time
            _speech_end = time.monotonic()
            _last_play = None  # Windows plays it itself: nothing to compare the echo with
        except KeyboardInterrupt:
            self.speaker.Speak("", 2)  # 2 = stop speaking now
            raise PatientHungUp()

    def _fetcher(self, engine, lang):
        """The function that turns one sentence into 24 kHz audio for this engine."""
        if engine == "grok":
            return lambda text, voice: self._grok_audio(text, voice, lang)
        return self._online_audio

    @staticmethod
    def _grok_audio(text, voice, lang):
        """The text spoken by a Grok voice (xAI), as 24 kHz audio."""
        import numpy as np
        try:
            reply = grok_http().post(GROK_TTS_URL, headers={"Authorization": "Bearer " + xai_key()}, timeout=15,
                                     json={"text": text, "voice_id": voice, "language": lang,
                                           "output_format": {"codec": "pcm", "sample_rate": ONLINE_RATE}})
        except KeyboardInterrupt:
            raise PatientHungUp()
        reply.raise_for_status()
        audio = np.frombuffer(reply.content, dtype="<i2").astype("float32") / 32768  # 16-bit samples
        return trim_silence(audio, ONLINE_RATE)

    @staticmethod
    def _online_audio(text, voice):
        """The text spoken by a Microsoft online voice, as 24 kHz audio."""
        import io
        import av  # decodes the mp3 (installed with faster-whisper)
        import edge_tts
        import numpy as np
        try:
            mp3 = b"".join(chunk["data"] for chunk in edge_tts.Communicate(text, voice).stream_sync()
                           if chunk["type"] == "audio")
        except KeyboardInterrupt:
            raise PatientHungUp()
        resampler = av.AudioResampler(format="flt", layout="mono", rate=ONLINE_RATE)
        pieces = []
        with av.open(io.BytesIO(mp3)) as container:
            for frame in container.decode(audio=0):
                pieces += [f.to_ndarray().reshape(-1) for f in resampler.resample(frame)]
        return trim_silence(np.concatenate(pieces), ONLINE_RATE)

    @staticmethod
    def _play(audio, sample_rate):
        """Play audio, checking every 50 ms so Ctrl+C can stop it (sd.wait() can't be interrupted).
        The speakers are opened for each sentence only: kept open, Remote Desktop queues up all
        the silence in between and the voice arrives later and later (up to a minute)."""
        import time
        import numpy as np
        import sounddevice as sd
        global _speech_end, _last_play
        audio = np.asarray(audio, dtype="float32").reshape(-1)
        lead_in = np.zeros(int(sample_rate * 0.15), dtype="float32")  # wakes the sound channel
        loud = np.flatnonzero(np.abs(audio) > 0.01)
        last_word = (loud[-1] + 1) if len(loud) else 0
        started = time.monotonic()
        sd.play(np.concatenate([lead_in, audio]), sample_rate)
        _speech_end = started + (len(lead_in) + last_word) / sample_rate  # the pause after it is silence
        # Remembered so listen() can find this sound coming back into the microphone.
        _last_play = (started + len(lead_in) / sample_rate, loudness_steps(audio, sample_rate))
        try:
            while sd.get_stream().active:
                time.sleep(0.05)
        except KeyboardInterrupt:
            sd.stop()
            raise PatientHungUp()

    def _echo_wait(self):
        """Seconds from the voice's last word until its echo has left the microphone.
        Measured on the piece just played; otherwise the last measurement, or ECHO_SECONDS."""
        global _echo_delay
        if _last_play is not None:
            start, played = _last_play
            delay = echo_delay(played, self.mic.levels_since(start))
            if delay is not None:
                if _echo_delay is None or abs(delay - _echo_delay) > 0.1:
                    print("[echo] The voice comes back into the microphone %.1f s late; listening after that." % delay)
                _echo_delay = delay
        return (ECHO_SECONDS if _echo_delay is None else _echo_delay) + ECHO_MARGIN

    def listen(self, language, settings, since=None, retried=False):
        import numpy as np

        chunks = []
        if since is None:
            # Start right after the voice's echo has passed, not before (or the end of the
            # question is taken as your answer). An answer that starts sooner is still kept
            # from that moment on: the microphone remembers the last 20 seconds.
            since = _speech_end + self._echo_wait()
        self.mic.start(since=since)
        try:
            print("[listening... speak now. Say \"hang up\" (or Ctrl+C) to end the call]")
            ears = Endpointer(self.threshold,
                              settings.get("max_silence_seconds", 5),
                              settings.get("max_speech_seconds", 15))
            quiet_mic = 0
            while True:
                data = self.mic.read()
                if data is None:
                    quiet_mic += 1
                    if quiet_mic > 2:
                        print("[mic] Still no sound from the microphone. Counting this answer as silence."
                              " Check that the microphone is connected and allowed in Remote Desktop.")
                        state = "no_speech"
                        break
                    print("[mic] The microphone stopped sending sound. Reopening it...")
                    self.mic.reopen()
                    self.mic.start()
                    continue
                chunks.append(data)
                state = ears.feed(float(np.sqrt(np.mean(data ** 2))))
                if state in ("no_speech", "done"):
                    break
        except KeyboardInterrupt:
            raise PatientHungUp()
        finally:
            self.mic.stop()
        if state == "no_speech":
            print("[heard] (silence)")
            return ""
        audio = np.concatenate(chunks)
        save_answer(audio)
        audio = louder(audio)
        hints = ", ".join(settings.get("hints") or []) or None
        try:
            heard = ""
            # The speech filter cleans up noise but can drop a short, quiet "yes": then try without it.
            for vad in (True, False):
                segments, _ = self.model.transcribe(audio, language=lang_key(language), initial_prompt=hints,
                                                    beam_size=1, vad_filter=vad,
                                                    condition_on_previous_text=False, without_timestamps=True)
                heard = " ".join(s.text.strip() for s in segments).strip()
                if heard:
                    break
        except KeyboardInterrupt:
            raise PatientHungUp()
        # The word check is only a backup for when the delay couldn't be measured yet: a real
        # answer can sound like the end of the question ("...once you have a new appointment?"
        # -> "new appointment"), and with the measured delay the echo doesn't get in anyway.
        if heard and _echo_delay is None:
            answer = remove_echo(heard, _last_said)
            if answer != heard:
                print("[echo] The phone heard its own voice (%s)." % heard)
                if not answer:
                    if retried:
                        print("[heard] (nothing clear)")
                        return ""
                    print("[listening again]")
                    # From just after the echo, not from now: what you said while the phone was
                    # working this out is still in the microphone's memory, so it isn't lost.
                    return self.listen(language, settings,
                                       since=self.mic.last_time - END_SILENCE_SECONDS + BLOCK_SECONDS, retried=True)
                heard = answer
        print("[heard] %s" % (heard or "(nothing clear)"))
        if means_hang_up(heard):
            print("[phone] You hung up.")
            raise PatientHungUp()
        return heard

    def hangup(self):
        print("[phone] The call ends.")

    def transfer(self, extension, note):
        print("[phone] Transferred to extension %s." % extension)
        if note:
            print("[phone] Note for the staff member: %s" % note)
        return "answered"
