"""Clinic insights: one call returns every figure on the insights page for a date range."""

import uuid
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.deps import Actor, get_actor
from app.db.session import get_db
from app.services import insights as svc
from app.services.clinic_settings import get_clinic_settings

router = APIRouter()


class DayRevenue(BaseModel):
    day: date
    cents: int


class VetRevenue(BaseModel):
    staff_id: uuid.UUID | None
    name: str
    cents: int
    invoices: int


class ServiceRevenue(BaseModel):
    name: str
    cents: int
    quantity: int


class RevenueOut(BaseModel):
    total_cents: int
    invoice_count: int
    by_day: list[DayRevenue]
    by_vet: list[VetRevenue]
    by_service: list[ServiceRevenue]


class AppointmentStatsOut(BaseModel):
    booked_total: int
    completed: int
    no_show: int
    cancelled: int
    unresolved: int
    no_show_rate: float | None


class DurationSummary(BaseModel):
    samples: int
    average: float | None
    median: float | None
    p90: float | None


class TimingsOut(BaseModel):
    wait_minutes: DurationSummary
    consult_minutes: DurationSummary


class AgingBucket(BaseModel):
    label: str
    count: int
    cents: int


class UnpaidInvoice(BaseModel):
    invoice_id: uuid.UUID
    owner_name: str
    cents: int
    days_overdue: int
    due_date: date


class AgingOut(BaseModel):
    total_cents: int
    count: int
    buckets: list[AgingBucket]
    oldest: list[UnpaidInvoice]


class InsightsOut(BaseModel):
    start: date
    end: date
    currency: str
    revenue: RevenueOut
    appointments: AppointmentStatsOut
    timings: TimingsOut
    unpaid: AgingOut


@router.get("", response_model=InsightsOut)
def get_insights(
    start: date | None = None,
    end: date | None = None,
    db: Session = Depends(get_db),
    actor: Actor = Depends(get_actor),
) -> InsightsOut:
    """Defaults to the last 30 days. Unpaid-invoice aging is always as of today, whatever the range."""
    default = svc.default_range()
    rng = svc.Range(start or default.start, end or default.end)
    if rng.end < rng.start:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "end must not be before start")
    if (rng.end - rng.start).days >= svc.MAX_RANGE_DAYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Pick a range of at most {svc.MAX_RANGE_DAYS} days")
    return InsightsOut(
        start=rng.start,
        end=rng.end,
        currency=get_clinic_settings(db).currency,
        revenue=svc.revenue(db, rng),
        appointments=svc.appointment_stats(db, rng),
        timings=svc.timings(db, rng),
        unpaid=svc.unpaid_aging(db),
    )
