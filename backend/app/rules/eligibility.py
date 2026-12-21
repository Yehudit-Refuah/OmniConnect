"""Right before dialing: is each visit still waiting for a confirmation?
A patient or an operator may have cancelled, confirmed or moved it since the morning list."""
from datetime import datetime, timedelta
from typing import NamedTuple

from app.pbx.models import Call

PENDING = "PEN"  # TBD: the exact eCW code, same as @status_pending in 02_day_prior_confirmation_list.sql
MIN_LEAD = timedelta(minutes=30)  # TBD (manager): no call if the visit starts sooner than this


class VisitNow(NamedTuple):
    """How the visit looks in eCW right now."""
    status: str
    visit_datetime: datetime
    deleted: bool = False


def still_due(visit_datetime: datetime, current: VisitNow | None, now: datetime) -> bool:
    """Still pending, not deleted, still at the time we would read out,
    and not starting within MIN_LEAD (or already over)."""
    return (current is not None
            and not current.deleted
            and current.status == PENDING
            and current.visit_datetime == visit_datetime
            and visit_datetime - now > MIN_LEAD)


def check_call(call: Call, visits: dict[int, VisitNow], now: datetime) -> Call | None:
    """The call with only the visits that are still due, or None if none are left."""
    patients = []
    for patient in call.patients:
        appts = [a for a in patient.appointments
                 if still_due(a.visit_datetime, visits.get(a.appointment_id), now)]
        if appts:
            patients.append(patient.model_copy(update={"appointments": appts}))
    if not patients:
        return None
    return call.model_copy(update={"patients": patients})


# ---------- Where the current status comes from ----------
# Until B7: every fake visit is still PENDING at the time on the call, unless
# FAKE_STATUS says otherwise. From B7 on: one quick query to eCW (db/ecw/04_visit_status_now.sql).

FAKE_STATUS: dict[int, str] = {}  # to try a cancelled visit: {1001: "CANC"}


def current_visits(call: Call) -> dict[int, VisitNow]:
    return {a.appointment_id: VisitNow(FAKE_STATUS.get(a.appointment_id, PENDING), a.visit_datetime)
            for p in call.patients for a in p.appointments}
