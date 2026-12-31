import pytest

from app.conversation.intent import cancel_choice, match_words, wants_other_language, yes_or_no


@pytest.mark.parametrize("said, expected", [
    ("yeah we'll be there", "confirm"),
    ("Yes.", "confirm"),
    ("I need to cancel", "cancel"),
    ("I cant make it", "cancel"),
    ("I won't be there", "cancel"),
    ("can we do a different day", "reschedule"),
    ("yes but I need to reschedule", "unclear"),  # mixed -> AI or operator
    ("what?", "unclear"),
    ("I know", "unclear"),  # "know" must not count as "no"
    ("I'm not sure", "unclear"),  # "sure" alone would be a confirm
    ("of course not", "unclear"),
    ("I don't think I'll be there", "unclear"),
    ("I dont know if we'll be there", "unclear"),

])
def test_match_words(said, expected):
    assert match_words(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("cancel it now", "cancel_now"),
    ("cancel it in any case", "cancel_now"),
    ("only if I get a new time", "new_appointment"),
    ("cancel only if you find me another appointment", "new_appointment"),  # not cancel_now
    ("keep it until I have a new one", "new_appointment"),
    ("don't cancel", "keep"),  # not cancel_now
    ("never mind I can make it", "keep"),
    ("yes", "unclear"),  # doesn't say which choice -> operator
    ("not now", "unclear"),
    ("your appointment", "new_appointment"),
    ("Appointment.", "new_appointment"),
    ("cancel the appointment now", "cancel_now"),
    ("now", "cancel_now"),
    ("right now please", "cancel_now"),
    ("when I get a new one", "new_appointment"),
    ("only once I have a new one", "new_appointment"),
    ("wait", "new_appointment"),
])
def test_cancel_choice(said, expected):
    assert cancel_choice(said) == expected


@pytest.mark.parametrize("said, expected", [
    ("yes", "yes"), ("that's right", "yes"), ("no", "no"), ("hmm", "unclear"),
])
def test_yes_or_no(said, expected):
    assert yes_or_no(said) == expected


# ---------- Spanish ----------

@pytest.mark.parametrize("said, expected", [
    ("Sí, ahí estaré", "confirm"),
    ("claro que sí", "confirm"),
    ("No puedo ir", "cancel"),
    ("quiero cancelar", "cancel"),
    ("necesito otro día", "reschedule"),
    ("no estoy seguro", "unclear"),  # "no" + "seguro" -> mixed
    ("¿qué?", "unclear"),
    ("si puedo", "unclear"),  # "si" without the accent means "if"
])
def test_match_words_spanish(said, expected):
    assert match_words(said, "es") == expected


@pytest.mark.parametrize("said, expected", [
    ("cancélela ahora", "cancel_now"),
    ("solo si tengo otra cita", "new_appointment"),
    ("no la cancele", "keep"),  # not cancel_now
    ("ahora no", "unclear"),
    ("ahora", "cancel_now"),
    ("cuando tenga otra", "new_appointment"),
    ("espere", "new_appointment"),
    ("sí", "unclear"),
])
def test_cancel_choice_spanish(said, expected):
    assert cancel_choice(said, "es") == expected


@pytest.mark.parametrize("said, expected", [
    ("sí", "yes"), ("así es", "yes"), ("no", "no"), ("mmm", "unclear"),
])
def test_yes_or_no_spanish(said, expected):
    assert yes_or_no(said, "es") == expected


@pytest.mark.parametrize("said, lang, expected", [
    ("español", "en", True),
    ("Spanish please", "en", True),
    ("no hablo inglés", "en", True),
    ("yes", "en", False),
    ("English", "es", True),
    ("sí", "es", False),
])
def test_wants_other_language(said, lang, expected):
    assert wants_other_language(said, lang) == expected
