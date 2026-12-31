"""The computer phone's pure parts: when the patient has finished talking, and which voice to use.
No microphone, speakers or voice packages needed."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "pbx_connector"))

from computer_phone import Endpointer, is_language, pick_voice  # noqa: E402

LOUD, QUIET = 0.2, 0.0


def run(levels, **settings):
    """Feed loudness levels until the endpointer decides. Returns (decision, blocks used)."""
    ears = Endpointer(threshold=0.05, max_silence_seconds=settings.get("wait", 1.0),
                      max_speech_seconds=settings.get("speech", 3.0),
                      block_seconds=0.1, end_silence_seconds=0.5)
    for count, level in enumerate(levels, 1):
        state = ears.feed(level)
        if state in ("no_speech", "done"):
            return state, count
    return state, len(levels)


def test_silence_gives_up_after_max_silence():
    assert run([QUIET] * 50, wait=1.0) == ("no_speech", 10)


def test_speech_then_pause_is_done():
    state, used = run([QUIET] * 3 + [LOUD] * 10 + [QUIET] * 20)
    assert state == "done"
    assert used == 3 + 10 + 5  # stops 0.5 s after the patient goes quiet


def test_short_pause_mid_sentence_keeps_listening():
    state, used = run([LOUD] * 5 + [QUIET] * 3 + [LOUD] * 5 + [QUIET] * 10)
    assert state == "done"
    assert used == 5 + 3 + 5 + 5


def test_a_single_click_is_not_speech():
    assert run([QUIET, LOUD, QUIET, LOUD, QUIET] + [QUIET] * 20, wait=1.0)[0] == "no_speech"


def test_long_speech_is_cut_at_max_speech():
    state, used = run([LOUD] * 100, speech=3.0)
    assert state == "done"
    assert used == 3 + 30  # 3 blocks to start, then 3 seconds


def test_language_codes():
    assert is_language("409", "en")
    assert is_language("809", "en")       # en-GB
    assert is_language("540A", "es")      # es-US
    assert is_language("80A;C0A", "es")   # several codes: the first one counts
    assert not is_language("40D", "en")   # Hebrew
    assert not is_language("", "es")


def test_pick_voice_prefers_us_then_any():
    voices = [("Asaf", "40D"), ("George", "809"), ("Zira", "409"), ("Sabina", "80A")]
    assert pick_voice(voices, "en")[0] == "Zira"
    assert pick_voice(voices, "es")[0] == "Sabina"   # no US Spanish: any Spanish
    assert pick_voice([("Asaf", "40D")], "es") is None


def test_saying_hang_up_ends_the_call():
    from computer_phone import means_hang_up
    assert means_hang_up("Hang up.")
    assert means_hang_up("hang up")
    assert means_hang_up("Colgar.")
    # Only the words on their own: a normal answer that contains them doesn't count.
    assert not means_hang_up("Please don't hang up, I want to cancel")
    assert not means_hang_up("")


def test_refuah_is_respelled_for_the_english_voice_only():
    from computer_phone import pronounce
    assert pronounce("Hi, this is Refuah Health.", "en") == "Hi, this is Refooah Health."
    assert pronounce("Hola, le llamamos de Refuah Health.", "es") == "Hola, le llamamos de Refuah Health."


def test_online_voice_only_without_a_database(monkeypatch):
    from computer_phone import online_voice_allowed
    monkeypatch.delenv("OMNI_DB_URL", raising=False)
    assert online_voice_allowed({})
    assert online_voice_allowed({"OMNI_DB_URL": ""})
    assert not online_voice_allowed({"OMNI_DB_URL": "mssql+pyodbc://server/db"})


def test_split_sentences_keeps_dr_with_the_name():
    from computer_phone import split_sentences
    assert split_sentences("Sure. Test has an appointment with Dr. Example at 9:15 AM. Can you make it?") == [
        "Sure.", "Test has an appointment with Dr. Example at 9:15 AM.", "Can you make it?"]
    assert split_sentences("Claro. ¿Puede venir?") == ["Claro.", "¿Puede venir?"]


def test_speech_threshold_ignores_one_loud_leftover_and_has_limits():
    from computer_phone import MAX_LEVEL, MIN_LEVEL, speech_threshold
    assert speech_threshold([0.004] * 9 + [0.3]) == 3 * 0.004  # one echo block doesn't raise it
    assert speech_threshold([0.0] * 10) == MIN_LEVEL
    assert speech_threshold([0.2] * 10) == MAX_LEVEL


def test_trim_silence_keeps_the_words_and_a_short_pause():
    import numpy as np
    from computer_phone import trim_silence
    audio = np.concatenate([np.zeros(1000), np.full(500, 0.5), np.zeros(3000)]).astype("float32")
    trimmed = trim_silence(audio, 1000, pause_seconds=0.2)
    assert len(trimmed) == 500 + 200 and trimmed[0] == 0.5


def test_louder_turns_quiet_answers_up_but_not_silence():
    import numpy as np
    from computer_phone import louder
    quiet = np.array([0.0, 0.05, -0.1], dtype="float32")
    assert abs(float(np.max(np.abs(louder(quiet)))) - 0.8) < 1e-6
    silence = np.array([0.0, 0.001], dtype="float32")
    assert np.array_equal(louder(silence), silence)


def test_remove_echo():
    from computer_phone import remove_echo
    q = "Can you make it? Please say confirm, cancel, or reschedule."
    assert remove_echo(" cancel or reschedule.", q) == ""            # only the phone's own voice
    assert remove_echo("or reschedule. Confirm.", q) == "confirm"   # echo, then the answer
    assert remove_echo("Confirm.", q) == "Confirm."                  # a real answer stays
    assert remove_echo("Reschedule.", q) == "Reschedule."            # one word: a real answer
    assert remove_echo("No.", "Is that right? Please say yes or no.") == "No."
    assert remove_echo("yes or no", "Is that right? Please say yes or no.") == ""


def test_remove_echo_whisper_endings():
    from computer_phone import remove_echo
    q = "Can you make it? Please say confirm, cancel, or reschedule."
    assert remove_echo("or rescheduled.", q) == ""       # Whisper added a "d"
    cq = "Should we cancel it now, or only once you have a new appointment?"
    assert remove_echo("have a new appointment.", cq) == ""
    # A real "new appointment" looks just like this echo: that's why listen() uses the word
    # check only until the echo delay has been measured.
    assert remove_echo("New appointment.", cq) == ""
    assert remove_echo("Cancel now.", cq) == "Cancel now."


def test_loudness_steps():
    import numpy as np
    from computer_phone import loudness_steps
    audio = np.concatenate([np.zeros(480), np.ones(480) * 0.5])   # 30 ms quiet, 30 ms loud at 16 kHz
    assert list(np.round(loudness_steps(audio, 16000), 2)) == [0.0, 0.5]


def test_echo_delay_finds_the_lag():
    import numpy as np
    from computer_phone import echo_delay
    rng = np.random.default_rng(0)
    played = np.abs(rng.standard_normal(100))           # 3 s of "speech" loudness
    heard = np.concatenate([np.zeros(37), played * 0.1]) + 0.01 * rng.random(137)  # quiet echo, 1.11 s late
    assert abs(echo_delay(played, heard) - 37 * 0.03) < 1e-9


def test_echo_delay_no_echo_with_a_headset():
    import numpy as np
    from computer_phone import echo_delay
    rng = np.random.default_rng(0)
    played = np.abs(rng.standard_normal(100))
    assert echo_delay(played, 0.01 * rng.random(140)) is None   # only room noise
    assert echo_delay(played[:20], np.concatenate([np.zeros(37), played[:20]])) is None  # too short to tell
