"""Numbers for the clinic insights page: revenue, no-shows, wait and consult times, unpaid invoices.

Definitions (the page repeats these so nobody misreads a figure):
  * Revenue = invoices marked PAID, counted on the clinic-local day they were paid (cash basis).
    By vet follows the invoice's appointment; invoices with no appointment or no vet are "Unassigned".
    By service sums line amounts BEFORE discount and tax, so it will not add up to the total.
  * No-show rate = no-shows / (completed + no-shows + visits in progress or waiting), over booked
    appointments scheduled in the range. Walk-ins cannot no-show so they are left out, as are
    cancellations and bookings that are still in the future or unresolved.
  * Wait = check-in to start of consult; consult = start to completion. Only visits that have the
    timestamps count (visits from before they were recorded are ignored, not guessed).
  * Unpaid aging = ISSUED invoices as of today, aged from the due date (or the issue date when none).
"""

import statistics
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.clock import clinic_day_of, clinic_day_start_utc, clinic_today
from app.models.appointment import Appointment, AppointmentStatus
from app.models.invoice import Invoice, InvoiceLineItem, InvoiceStatus
from app.models.owner import Owner
from app.models.staff import StaffMember
from app.services.money import compute_totals

MAX_RANGE_DAYS = 366
AGING_BUCKETS = [("Not yet due", None, 0), ("1-30 days", 1, 30), ("31-60 days", 31, 60), ("61-90 days", 61, 90), ("Over 90 days", 91, None)]


@dataclass
class Range:
    start: date
    end: date  # inclusive

    @property
    def days(self) -> list[date]:
        return [self.start + timedelta(days=i) for i in range((self.end - self.start).days + 1)]

    @property
    def utc_bounds(self) -> tuple[datetime, datetime]:
        return clinic_day_start_utc(self.start), clinic_day_start_utc(self.end + timedelta(days=1))

    @property
    def local_bounds(self) -> tuple[datetime, datetime]:
        return datetime.combine(self.start, datetime.min.time()), datetime.combine(self.end + timedelta(days=1), datetime.min.time())


def default_range() -> Range:
    today = clinic_today()
    return Range(today - timedelta(days=29), today)


def _subtotals(db: Session, invoice_ids: list) -> dict:
    if not invoice_ids:
        return {}
    rows = db.execute(
        select(InvoiceLineItem.invoice_id, func.sum(InvoiceLineItem.quantity * InvoiceLineItem.unit_price_cents))
        .where(InvoiceLineItem.invoice_id.in_(invoice_ids))
        .group_by(InvoiceLineItem.invoice_id)
    ).all()
    return {invoice_id: int(total or 0) for invoice_id, total in rows}


def invoice_total(invoice: Invoice, subtotals: dict) -> int:
    return compute_totals(subtotals.get(invoice.id, 0), invoice.discount_cents, invoice.tax_rate_bps).total_cents


def revenue(db: Session, rng: Range) -> dict:
    lo, hi = rng.utc_bounds
    invoices = list(
        db.execute(
            select(Invoice).where(Invoice.status == InvoiceStatus.PAID, Invoice.paid_at >= lo, Invoice.paid_at < hi)
        ).scalars()
    )
    subtotals = _subtotals(db, [i.id for i in invoices])

    by_day: dict[date, int] = {d: 0 for d in rng.days}
    by_vet: dict = defaultdict(lambda: {"cents": 0, "invoices": 0})
    appointment_staff = {
        a_id: s_id
        for a_id, s_id in db.execute(
            select(Appointment.id, Appointment.staff_id).where(
                Appointment.id.in_([i.appointment_id for i in invoices if i.appointment_id])
            )
        ).all()
    } if invoices else {}

    total = 0
    for invoice in invoices:
        cents = invoice_total(invoice, subtotals)
        total += cents
        by_day[clinic_day_of(invoice.paid_at)] = by_day.get(clinic_day_of(invoice.paid_at), 0) + cents
        vet_id = appointment_staff.get(invoice.appointment_id)
        by_vet[vet_id]["cents"] += cents
        by_vet[vet_id]["invoices"] += 1

    names = {s.id: s.name for s in db.execute(select(StaffMember)).scalars()}
    vets = sorted(
        (
            {"staff_id": vid, "name": names.get(vid, "Unassigned") if vid else "Unassigned", **v}
            for vid, v in by_vet.items()
        ),
        key=lambda row: -row["cents"],
    )

    by_service: dict[str, dict] = {}
    if invoices:
        lines = db.execute(
            select(InvoiceLineItem.description, InvoiceLineItem.quantity, InvoiceLineItem.unit_price_cents).where(
                InvoiceLineItem.invoice_id.in_([i.id for i in invoices])
            )
        ).all()
        for description, quantity, unit_price in lines:
            key = " ".join(description.lower().split())
            entry = by_service.setdefault(key, {"name": description.strip(), "cents": 0, "quantity": 0})
            entry["cents"] += quantity * unit_price
            entry["quantity"] += quantity
    services = sorted(by_service.values(), key=lambda row: -row["cents"])

    return {
        "total_cents": total,
        "invoice_count": len(invoices),
        "by_day": [{"day": d, "cents": c} for d, c in sorted(by_day.items())],
        "by_vet": vets,
        "by_service": services[:20],
    }


def appointment_stats(db: Session, rng: Range) -> dict:
    lo, hi = rng.local_bounds
    rows = db.execute(
        select(Appointment.status, func.count()).where(
            Appointment.scheduled_at >= lo, Appointment.scheduled_at < hi, Appointment.source != "walk_in"
        ).group_by(Appointment.status)
    ).all()
    counts = {status: n for status, n in rows}
    completed = counts.get(AppointmentStatus.COMPLETED, 0)
    no_show = counts.get(AppointmentStatus.NO_SHOW, 0)
    in_flight = counts.get(AppointmentStatus.CHECKED_IN, 0) + counts.get(AppointmentStatus.IN_PROGRESS, 0)
    denominator = completed + no_show + in_flight
    return {
        "booked_total": sum(counts.values()),
        "completed": completed,
        "no_show": no_show,
        "cancelled": counts.get(AppointmentStatus.CANCELLED, 0),
        "unresolved": counts.get(AppointmentStatus.SCHEDULED, 0),
        "no_show_rate": (no_show / denominator) if denominator else None,
    }


def _summary(minutes: list[float]) -> dict:
    if not minutes:
        return {"samples": 0, "average": None, "median": None, "p90": None}
    ordered = sorted(minutes)
    p90 = ordered[min(len(ordered) - 1, int(round(0.9 * (len(ordered) - 1))))]
    return {
        "samples": len(ordered),
        "average": round(statistics.fmean(ordered), 1),
        "median": round(statistics.median(ordered), 1),
        "p90": round(p90, 1),
    }


def timings(db: Session, rng: Range) -> dict:
    lo, hi = rng.utc_bounds
    rows = db.execute(
        select(Appointment.checked_in_at, Appointment.started_at, Appointment.completed_at).where(
            Appointment.checked_in_at >= lo, Appointment.checked_in_at < hi, Appointment.started_at.is_not(None)
        )
    ).all()
    waits = [(started - checked).total_seconds() / 60 for checked, started, _ in rows]
    consults = [(done - started).total_seconds() / 60 for _, started, done in rows if done is not None]
    return {
        "wait_minutes": _summary([w for w in waits if w >= 0]),
        "consult_minutes": _summary([c for c in consults if c >= 0]),
    }


def unpaid_aging(db: Session, limit: int = 10) -> dict:
    today = clinic_today()
    invoices = list(db.execute(select(Invoice).where(Invoice.status == InvoiceStatus.ISSUED)).scalars())
    subtotals = _subtotals(db, [i.id for i in invoices])
    owners = {o.id: o for o in db.execute(select(Owner).where(Owner.id.in_([i.owner_id for i in invoices]))).scalars()} if invoices else {}

    buckets = [{"label": label, "count": 0, "cents": 0} for label, _, _ in AGING_BUCKETS]
    oldest = []
    total = 0
    for invoice in invoices:
        due = invoice.due_date or (clinic_day_of(invoice.issued_at) if invoice.issued_at else today)
        overdue_days = (today - due).days
        cents = invoice_total(invoice, subtotals)
        total += cents
        for bucket, (_, low, high) in zip(buckets, AGING_BUCKETS):
            if (low is None or overdue_days >= low) and (high is None or overdue_days <= high):
                bucket["count"] += 1
                bucket["cents"] += cents
                break
        owner = owners.get(invoice.owner_id)
        oldest.append(
            {
                "invoice_id": invoice.id,
                "owner_name": f"{owner.first_name} {owner.last_name}" if owner else "Unknown",
                "cents": cents,
                "days_overdue": max(overdue_days, 0),
                "due_date": due,
            }
        )
    oldest.sort(key=lambda row: (-row["days_overdue"], -row["cents"]))
    return {"total_cents": total, "count": len(invoices), "buckets": buckets, "oldest": oldest[:limit]}
