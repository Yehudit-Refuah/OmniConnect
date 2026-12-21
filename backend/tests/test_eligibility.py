from datetime import timedelta

import pytest

from app.pbx.router import FAKE_CALLS
from app.rules.eligibility import PENDING, VisitNow, check_call

CALL = FAKE_CALLS[0]
APPT = CALL.patients[0].appointments[0]
NOW = APPT.visit_datetime - timedelta(hours=20)  # the day before, around 1:30 PM


def visits(status=PENDING, moved=timedelta(0), deleted=False):
    return {APPT.appointment_id: VisitNow(status, APPT.visit_datetime + moved, deleted)}


def test_still_pending_is_called():
    assert check_call(CALL, visits(), NOW) == CALL


@pytest.mark.parametrize("change", [
    {"status": "CANC"},              # cancelled by an operator
    {"status": "CONFSMS"},           # confirmed some other way
    {"deleted": True},               # deleted from the schedule
    {"moved": timedelta(hours=2)},   # moved to another time
])
def test_changed_visit_is_skipped(change):
    assert check_call(CALL, visits(**change), NOW) is None


def test_visit_not_found_is_skipped():
    assert check_call(CALL, {}, NOW) is None


@pytest.mark.parametrize("before_visit, called", [
    (timedelta(hours=2), True),       # 2 hours before: fine
    (timedelta(minutes=31), True),
    (timedelta(minutes=30), False),   # starts too soon: the patient may be on the way
    (timedelta(minutes=-10), False),  # already started
])
def test_too_late_to_call(before_visit, called):
    now = APPT.visit_datetime - before_visit
    assert (check_call(CALL, visits(), now) is not None) == called


def test_only_the_visits_still_due_are_kept():
    second = APPT.model_copy(update={"appointment_id": 1002})
    patient = CALL.patients[0].model_copy(update={"appointments": [APPT, second]})
    two_visits = CALL.model_copy(update={"patients": [patient]})
    checked = check_call(two_visits, {1002: VisitNow(PENDING, APPT.visit_datetime)}, NOW)
    assert [a.appointment_id for p in checked.patients for a in p.appointments] == [1002]
