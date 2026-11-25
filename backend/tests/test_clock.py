"""Clinic-timezone day boundaries (no DB needed)."""

from datetime import date, datetime

import pytest

from app.config import get_settings
from app.core import clock


@pytest.fixture()
def tz(monkeypatch):
    def set_tz(name):
        monkeypatch.setattr(get_settings(), "CLINIC_TIMEZONE", name)

    return set_tz


def test_day_start_follows_clinic_timezone(tz):
    tz("Asia/Kuala_Lumpur")  # UTC+8, no DST
    # Local midnight on 1 Aug = 16:00 UTC the previous day.
    assert clock.clinic_day_start_utc(date(2026, 8, 1)) == datetime(2026, 7, 31, 16, 0)


def test_utc_late_evening_is_next_clinic_day(tz):
    tz("Asia/Kuala_Lumpur")
    assert clock.clinic_day_of(datetime(2026, 7, 31, 17, 0)) == date(2026, 8, 1)


def test_utc_default_is_identity(tz):
    tz("UTC")
    assert clock.clinic_day_start_utc(date(2026, 8, 1)) == datetime(2026, 8, 1, 0, 0)


def test_dst_zone_offset_changes_with_season(tz):
    tz("America/New_York")
    assert clock.clinic_day_start_utc(date(2026, 1, 15)) == datetime(2026, 1, 15, 5, 0)  # EST
    assert clock.clinic_day_start_utc(date(2026, 7, 15)) == datetime(2026, 7, 15, 4, 0)  # EDT
