"""Several visits on one call (a family sharing a phone). Made-up people only. IDs a-test-04xx."""
from datetime import timedelta

from app.conversation import flow
from app.conversation.texts import spoken_list, spoken_provider
from app.pbx import router


def family(attempt_id, *, kid_days_later=0, kid_place=None, language="en-US", second_visit_for_test=False):
    """Test (with Dr. Example) + Child (with Rachel Sample, NP), copied from the fake call."""
    call = router.FAKE_CALLS[0]
    test = call.patients[0]
    visit = test.appointments[0]
    kid_visit = visit.model_copy(update={
        "appointment_id": 2, "provider": "Rachel Sample, NP",
        "facility": kid_place or visit.facility,
        "visit_datetime": visit.visit_datetime + timedelta(days=kid_days_later, minutes=45),
        "arrival_datetime": visit.arrival_datetime + timedelta(days=kid_days_later, minutes=45)})
    if second_visit_for_test:
        extra = kid_visit.model_copy(update={"appointment_id": 3, "provider": "Dr. Second"})
        test = test.model_copy(update={"appointments": [visit, extra]})
    kid = test.model_copy(update={"patient_name": "Child Test", "mrn": "TEST000002", "appointments": [kid_visit]})
    return call.model_copy(update={"attempt_id": attempt_id, "language": language, "patients": [test, kid]})


def test_same_day_and_place_says_them_once():
    say = flow.start(family("a-test-0401")).say
    assert say.startswith("Hi, this is Refuah Health calling to confirm appointments. Para español, diga español.")
    assert ("Test has an appointment with Dr. Example at 9:15 AM, and Child has an appointment with "
            "Rachel Sample at 10:00 AM, on ") in say
    assert say.count("Test Facility") == 1
    assert say.endswith("Can you make these appointments? Please say confirm, cancel, or reschedule.")


def test_different_days_say_each_visit_in_full():
    say = flow.start(family("a-test-0402", kid_days_later=1)).say
    assert "Test has an appointment with Dr. Example at Test Facility on " in say
    assert "Child has an appointment with Rachel Sample at Test Facility on " in say
    assert say.endswith("Can you make these appointments? Please say confirm, cancel, or reschedule.")


def test_one_person_with_two_visits():
    say = flow.start(family("a-test-0403", second_visit_for_test=True)).say
    assert "Test has an appointment with Dr. Example at 9:15 AM and with Dr. Second at 10:00 AM, and Child" in say


def test_confirm_says_appointments_are_confirmed():
    call = family("a-test-0404")
    flow.start(call)
    answer = flow.on_reply(call, "yes")
    assert answer.action == "hangup" and "your appointments are confirmed" in answer.say


def test_cancel_with_several_visits_goes_to_a_person():
    call = family("a-test-0405")
    flow.start(call)
    answer = flow.on_reply(call, "I want to cancel")
    assert answer.action == "transfer"


def test_repeat_and_silence_use_the_family_question():
    call = family("a-test-0406")
    flow.start(call)
    assert flow.on_reply(call, "what time?").say.endswith("Can you make these appointments? Please say confirm, cancel, or reschedule.")
    assert flow.on_no_input(call).say.endswith("Can you make these appointments? Please say confirm, cancel, or reschedule.")


def test_family_in_spanish():
    say = flow.start(family("a-test-0407", language="es-US")).say
    assert say.startswith("Hola, le llamamos de Refuah Health para confirmar unas citas.")
    assert "Test tiene una cita con Dr. Example a las 9:15 de la mañana y Child tiene una cita con Rachel Sample" in say
    assert say.endswith("¿Puede venir a estas citas? Por favor diga confirmar, cancelar o cambiar.")


def test_helpers():
    assert spoken_provider("Rachel Sample, NP") == "Rachel Sample"
    assert spoken_provider("Dr. Example") == "Dr. Example"
    assert spoken_list(["A", "B", "C"]) == "A, B, and C"
    assert spoken_list(["A", "B"], "es") == "A y B"
