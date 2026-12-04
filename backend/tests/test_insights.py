"""Owner/clinic insights: revenue, no-show rate, wait and consult times, unpaid aging."""

from datetime import date, datetime, timedelta

import pytest

from app.core.clock import clinic_day_start_utc, clinic_today, utc_now
from app.models.appointment import Appointment, AppointmentStatus
from app.models.invoice import Invoice, InvoiceLineItem, InvoiceStatus, PaymentMethod
from app.models.staff import StaffMember
from app.services.insights import unpaid_aging

# A range far in the past, so rows already in the dev database cannot leak into the figures.
RANGE = {"start": "2001-03-01", "end": "2001-03-31"}


def _noon_utc(day: date) -> datetime:
    return clinic_day_start_utc(day) + timedelta(hours=12)


def _invoice(db_session, owner, *, status=InvoiceStatus.PAID, day=date(2001, 3, 10), lines=(("Exam", 1, 5000),),
             appointment=None, discount=0, tax_bps=0, due=None, issued=None) -> Invoice:
    inv = Invoice(
        owner_id=owner.id, appointment_id=appointment.id if appointment else None, status=status,
        discount_cents=discount, tax_rate_bps=tax_bps, due_date=due,
        issued_at=issued or _noon_utc(day), paid_at=_noon_utc(day) if status == InvoiceStatus.PAID else None,
        payment_method=PaymentMethod.CASH if status == InvoiceStatus.PAID else None,
    )
    db_session.add(inv)
    db_session.flush()
    for description, qty, price in lines:
        db_session.add(InvoiceLineItem(invoice_id=inv.id, description=description, quantity=qty, unit_price_cents=price))
    db_session.flush()
    return inv


def _appt(db_session, pet, when, status, source="staff", staff=None, **kw) -> Appointment:
    obj = Appointment(pet_id=pet.id, scheduled_at=when, status=status, source=source, staff_id=staff.id if staff else None, **kw)
    db_session.add(obj)
    db_session.flush()
    return obj


def _get(client, headers, **params):
    r = client.get("/api/insights", params={**RANGE, **params}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_insights_require_login_and_validate_range(client, auth_headers):
    assert client.get("/api/insights").status_code == 401
    assert client.get("/api/insights", params={"start": "2001-03-10", "end": "2001-03-01"}, headers=auth_headers).status_code == 422
    assert client.get("/api/insights", params={"start": "1999-01-01", "end": "2001-03-01"}, headers=auth_headers).status_code == 422


def test_revenue_by_day_vet_and_service(client, auth_headers, db_session, owner, pet):
    vet = StaffMember(name="Dr Insight", bookable=True)
    db_session.add(vet)
    db_session.flush()
    visit = _appt(db_session, pet, datetime(2001, 3, 10, 10), AppointmentStatus.COMPLETED, staff=vet)

    # 2 x 5000 + 1 x 2500 = 12500, 10% off the subtotal... discount is a flat amount here: 500, tax 10% on the rest.
    _invoice(db_session, owner, day=date(2001, 3, 10), appointment=visit,
             lines=(("Exam", 2, 5000), ("Vaccine", 1, 2500)), discount=500, tax_bps=1000)
    _invoice(db_session, owner, day=date(2001, 3, 11), lines=(("exam ", 1, 5000),))
    _invoice(db_session, owner, day=date(2001, 3, 12), status=InvoiceStatus.ISSUED, lines=(("Exam", 1, 9999),))  # unpaid: not revenue
    _invoice(db_session, owner, day=date(2001, 3, 13), status=InvoiceStatus.VOID, lines=(("Exam", 1, 9999),))
    _invoice(db_session, owner, day=date(2001, 4, 20), lines=(("Exam", 1, 9999),))  # outside the range

    data = _get(client, auth_headers)
    revenue = data["revenue"]
    assert revenue["invoice_count"] == 2
    assert revenue["total_cents"] == 13200 + 5000  # (12500-500)*1.10 = 13200
    days = {d["day"]: d["cents"] for d in revenue["by_day"]}
    assert days["2001-03-10"] == 13200 and days["2001-03-11"] == 5000 and days["2001-03-12"] == 0
    assert len(revenue["by_day"]) == 31

    by_vet = {v["name"]: v for v in revenue["by_vet"]}
    assert by_vet["Dr Insight"]["cents"] == 13200 and by_vet["Unassigned"]["cents"] == 5000

    services = {s["name"].strip().lower(): s for s in revenue["by_service"]}
    assert services["exam"]["cents"] == 15000 and services["exam"]["quantity"] == 3  # case/space-insensitive merge
    assert services["vaccine"]["cents"] == 2500


def test_no_show_rate_counts_booked_visits_only(client, auth_headers, db_session, pet):
    when = datetime(2001, 3, 5, 10)
    for status in (AppointmentStatus.COMPLETED, AppointmentStatus.COMPLETED, AppointmentStatus.COMPLETED, AppointmentStatus.NO_SHOW):
        _appt(db_session, pet, when, status)
    _appt(db_session, pet, when, AppointmentStatus.CANCELLED)                    # not an attendance outcome
    _appt(db_session, pet, when, AppointmentStatus.SCHEDULED)                    # unresolved
    _appt(db_session, pet, when, AppointmentStatus.COMPLETED, source="walk_in")  # walk-ins cannot no-show

    stats = _get(client, auth_headers)["appointments"]
    assert (stats["completed"], stats["no_show"], stats["cancelled"], stats["unresolved"]) == (3, 1, 1, 1)
    assert stats["no_show_rate"] == pytest.approx(0.25)


def test_no_show_rate_is_null_without_data(client, auth_headers):
    assert _get(client, auth_headers, start="2002-01-01", end="2002-01-02")["appointments"]["no_show_rate"] is None


def test_wait_and_consult_times(client, auth_headers, db_session, pet):
    base = _noon_utc(date(2001, 3, 6))
    for wait, consult in ((10, 20), (20, 30), (30, 40)):
        _appt(
            db_session, pet, datetime(2001, 3, 6, 12), AppointmentStatus.COMPLETED,
            checked_in_at=base, started_at=base + timedelta(minutes=wait), completed_at=base + timedelta(minutes=wait + consult),
        )
    # no timestamps recorded (older visit) -> must not count as a 0-minute wait
    _appt(db_session, pet, datetime(2001, 3, 6, 12), AppointmentStatus.COMPLETED, checked_in_at=base)
    # started but not finished -> counts for wait only
    _appt(db_session, pet, datetime(2001, 3, 6, 12), AppointmentStatus.IN_PROGRESS,
          checked_in_at=base, started_at=base + timedelta(minutes=40))

    timings = _get(client, auth_headers)["timings"]
    assert timings["wait_minutes"]["samples"] == 4
    assert timings["wait_minutes"]["median"] == 25 and timings["wait_minutes"]["average"] == 25
    assert timings["consult_minutes"]["samples"] == 3
    assert timings["consult_minutes"]["average"] == 30 and timings["consult_minutes"]["median"] == 30


def test_unpaid_invoice_aging_buckets(client, auth_headers, db_session, owner):
    today = clinic_today()
    ids = {}
    for label, days_overdue in (("current", -5), ("early", 10), ("mid", 45), ("late", 75), ("ancient", 200)):
        inv = _invoice(
            db_session, owner, status=InvoiceStatus.ISSUED, lines=((f"{label}", 1, 1000),),
            due=today - timedelta(days=days_overdue),
        )
        ids[label] = str(inv.id)
    _invoice(db_session, owner, status=InvoiceStatus.PAID, lines=(("paid", 1, 1000),), due=today - timedelta(days=500))
    _invoice(db_session, owner, status=InvoiceStatus.DRAFT, lines=(("draft", 1, 1000),), due=today - timedelta(days=500))

    unpaid = _get(client, auth_headers)["unpaid"]
    rows = {str(r["invoice_id"]): r for r in unpaid_aging(db_session, limit=100_000)["oldest"]}
    assert rows[ids["ancient"]]["days_overdue"] == 200 and rows[ids["current"]]["days_overdue"] == 0
    buckets = {b["label"]: b for b in unpaid["buckets"]}
    # Other issued invoices may already exist in the dev DB, so assert on at-least + our own rows.
    for label in ("Not yet due", "1-30 days", "31-60 days", "61-90 days", "Over 90 days"):
        assert buckets[label]["count"] >= 1 and buckets[label]["cents"] >= 1000
    assert unpaid["total_cents"] == sum(b["cents"] for b in unpaid["buckets"])
    assert unpaid["count"] == sum(b["count"] for b in unpaid["buckets"])
    assert unpaid["oldest"][0]["days_overdue"] >= 200  # the list is sorted oldest first


def test_unpaid_without_due_date_ages_from_issue_date(db_session, owner):
    inv = _invoice(db_session, owner, status=InvoiceStatus.ISSUED, lines=(("old", 1, 4321),), due=None,
                   issued=utc_now() - timedelta(days=40))
    rows = unpaid_aging(db_session, limit=100_000)["oldest"]
    row = next(r for r in rows if r["invoice_id"] == inv.id)
    assert row["cents"] == 4321 and 39 <= row["days_overdue"] <= 41  # due on receipt; +-1 for the clinic-day boundary
