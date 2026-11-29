from datetime import datetime, timedelta

from app.core.clock import clinic_tz
from app.models.appointment import Appointment, AppointmentStatus
from app.services.money import compute_totals

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def test_settings_require_auth(client):
    assert client.get("/api/settings").status_code == 401


def test_defaults_are_created_on_first_read(client, auth_headers):
    body = client.get("/api/settings", headers=auth_headers).json()
    assert body["currency"] == "USD"
    assert body["open_time"].startswith("09:00") and body["close_time"].startswith("17:00")
    assert body["slot_minutes"] == 30
    assert body["has_logo"] is False
    assert body["timezone"]  # falls back to the server default


def test_update_settings_and_audit(client, auth_headers):
    response = client.patch(
        "/api/settings",
        json={
            "name": "Happy Paws Vet", "address": "1 Main St", "tax_id": "TAX-123", "currency": "myr",
            "tax_label": "SST", "default_tax_rate_bps": 600, "slot_minutes": 20,
            "open_time": "08:30:00", "close_time": "18:00:00",
            "holidays": [{"date": "2026-12-25", "label": "Christmas"}],
        },
        headers=auth_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["name"], body["currency"], body["tax_label"], body["default_tax_rate_bps"]) == ("Happy Paws Vet", "MYR", "SST", 600)
    assert body["holidays"] == [{"date": "2026-12-25", "label": "Christmas"}]
    assert client.get("/api/settings", headers=auth_headers).json()["tax_id"] == "TAX-123"
    logs = client.get("/api/audit-logs?entity_type=clinic_settings", headers=auth_headers).json()
    assert logs and logs[0]["action"] == "update"


def test_settings_validation(client, auth_headers):
    def bad(payload):
        return client.patch("/api/settings", json=payload, headers=auth_headers).status_code

    assert bad({"currency": "DOLLARS"}) == 422
    assert bad({"timezone": "Mars/Olympus"}) == 422
    assert bad({"open_time": "18:00:00", "close_time": "09:00:00"}) == 422
    assert bad({"open_time": "20:00:00"}) == 422  # after the saved closing time
    assert bad({"slot_minutes": 1}) == 422
    assert bad({"default_tax_rate_bps": 20000}) == 422
    assert bad({"open_weekdays": [7]}) == 422
    assert bad({"name": None}) == 422


def test_timezone_change_applies_to_the_clock(client, auth_headers):
    client.patch("/api/settings", json={"timezone": "Asia/Kuala_Lumpur"}, headers=auth_headers)
    assert str(clinic_tz()) == "Asia/Kuala_Lumpur"
    assert client.get("/api/settings", headers=auth_headers).json()["timezone"] == "Asia/Kuala_Lumpur"


def test_logo_upload_download_delete(client, auth_headers):
    up = client.put("/api/settings/logo", content=PNG, headers={**auth_headers, "Content-Type": "image/png"})
    assert up.status_code == 204
    assert client.get("/api/settings", headers=auth_headers).json()["has_logo"] is True
    down = client.get("/api/settings/logo", headers=auth_headers)
    assert down.status_code == 200 and down.content == PNG and down.headers["content-type"] == "image/png"
    assert client.delete("/api/settings/logo", headers=auth_headers).status_code == 204
    assert client.get("/api/settings/logo", headers=auth_headers).status_code == 404


def test_logo_rejects_svg_and_oversize(client, auth_headers):
    svg = client.put("/api/settings/logo", content=b"<svg/>", headers={**auth_headers, "Content-Type": "image/svg+xml"})
    assert svg.status_code == 415
    big = client.put(
        "/api/settings/logo", content=b"0" * (512 * 1024 + 1), headers={**auth_headers, "Content-Type": "image/png"}
    )
    assert big.status_code == 413


# ----------------------------------------------------------------- availability


def test_availability_lists_slots_and_marks_taken(client, auth_headers, db_session, pet):
    client.patch(
        "/api/settings",
        json={"timezone": "UTC", "open_time": "09:00:00", "close_time": "11:00:00", "slot_minutes": 30,
              "open_weekdays": [0, 1, 2, 3, 4, 5, 6]},
        headers=auth_headers,
    )
    day = "2030-03-04"
    db_session.add(Appointment(pet_id=pet.id, scheduled_at=datetime(2030, 3, 4, 9, 30)))
    db_session.add(Appointment(pet_id=pet.id, scheduled_at=datetime(2030, 3, 4, 10, 0), status=AppointmentStatus.CANCELLED))
    db_session.flush()

    body = client.get(f"/api/settings/availability?day={day}", headers=auth_headers).json()
    assert body["closed_reason"] is None
    starts = [(s["start"][11:16], s["taken"]) for s in body["slots"]]
    assert starts == [("09:00", False), ("09:30", True), ("10:00", False), ("10:30", False)]


def test_availability_slots_are_clinic_wall_clock_times(client, auth_headers):
    client.patch(
        "/api/settings",
        json={"timezone": "Asia/Kuala_Lumpur", "open_time": "09:00:00", "close_time": "10:00:00", "slot_minutes": 60,
              "open_weekdays": [0, 1, 2, 3, 4, 5, 6]},
        headers=auth_headers,
    )
    body = client.get("/api/settings/availability?day=2030-03-04", headers=auth_headers).json()
    # Slots are clinic wall-clock times, whatever the zone: exactly what the schedule form submits.
    assert [s["start"][11:16] for s in body["slots"]] == ["09:00"]


def test_availability_closed_on_holidays_and_closed_weekdays(client, auth_headers):
    client.patch(
        "/api/settings",
        json={"holidays": [{"date": "2030-03-04", "label": "Founders Day"}], "open_weekdays": [0, 1, 2, 3, 4]},
        headers=auth_headers,
    )
    holiday = client.get("/api/settings/availability?day=2030-03-04", headers=auth_headers).json()
    assert holiday["slots"] == [] and "Founders Day" in holiday["closed_reason"]
    saturday = client.get("/api/settings/availability?day=2030-03-09", headers=auth_headers).json()
    assert saturday["slots"] == [] and saturday["closed_reason"]


# ------------------------------------------------------------- invoice money


def test_compute_totals_rounding_and_caps():
    assert compute_totals(10000, 0, 0).total_cents == 10000
    assert compute_totals(10000, 0, 600).tax_cents == 600
    assert compute_totals(999, 0, 825).tax_cents == 82  # 82.4175 -> 82
    assert compute_totals(1000, 0, 825).tax_cents == 83  # 82.5 rounds half up
    assert compute_totals(10000, 2000, 1000).total_cents == 8800  # tax on the discounted amount
    assert compute_totals(5000, 9999, 1000).total_cents == 0  # discount capped at the subtotal


def test_new_invoice_snapshots_currency_and_tax(client, auth_headers, owner):
    client.patch(
        "/api/settings", json={"currency": "MYR", "tax_label": "SST", "default_tax_rate_bps": 600}, headers=auth_headers
    )
    invoice = client.post("/api/invoices", json={"owner_id": str(owner.id)}, headers=auth_headers).json()
    assert (invoice["currency"], invoice["tax_label"], invoice["tax_rate_bps"]) == ("MYR", "SST", 600)

    client.patch("/api/settings", json={"currency": "EUR", "default_tax_rate_bps": 0}, headers=auth_headers)
    again = client.get(f"/api/invoices/{invoice['id']}", headers=auth_headers).json()
    assert (again["currency"], again["tax_rate_bps"]) == ("MYR", 600)  # existing invoices don't change


def test_invoice_totals_with_discount_and_tax(client, auth_headers, owner):
    client.patch("/api/settings", json={"default_tax_rate_bps": 1000}, headers=auth_headers)
    invoice = client.post("/api/invoices", json={"owner_id": str(owner.id)}, headers=auth_headers).json()
    iid = invoice["id"]
    client.post(f"/api/invoices/{iid}/line-items", json={"description": "Exam", "quantity": 1, "unit_price_cents": 10000}, headers=auth_headers)

    patched = client.patch(f"/api/invoices/{iid}", json={"discount_cents": 2000}, headers=auth_headers)
    assert patched.status_code == 200
    body = patched.json()
    assert (body["subtotal_cents"], body["applied_discount_cents"], body["tax_cents"], body["total_cents"]) == (10000, 2000, 800, 8800)

    listed = next(i for i in client.get("/api/invoices", headers=auth_headers).json() if i["id"] == iid)
    assert listed["total_cents"] == 8800


def test_invoice_discount_cannot_exceed_subtotal_and_freezes_after_issue(client, auth_headers, owner):
    invoice = client.post("/api/invoices", json={"owner_id": str(owner.id)}, headers=auth_headers).json()
    iid = invoice["id"]
    client.post(f"/api/invoices/{iid}/line-items", json={"description": "Exam", "quantity": 1, "unit_price_cents": 1000}, headers=auth_headers)
    assert client.patch(f"/api/invoices/{iid}", json={"discount_cents": 1001}, headers=auth_headers).status_code == 422
    client.patch(f"/api/invoices/{iid}/status", json={"status": "issued"}, headers=auth_headers)
    assert client.patch(f"/api/invoices/{iid}", json={"discount_cents": 5}, headers=auth_headers).status_code == 409
