import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import (
    appointments,
    assistant,
    audit,
    auth,
    booking,
    calendar,
    catalog,
    health,
    imports,
    insights,
    invoices,
    knowledge,
    owners,
    pets,
    prescriptions,
    records,
    reminders,
    rooms,
    settings as clinic_settings_api,
    staff,
    triage,
)
from app.config import get_settings
from app.core.clock import set_clinic_timezone
from app.logging_config import configure_logging

configure_logging()
logger = logging.getLogger("app.request")

settings = get_settings()



@asynccontextmanager
async def lifespan(_: FastAPI):
    # Pick up the timezone saved on the Clinic settings page. Best effort: if the
    # DB is not reachable yet, the CLINIC_TIMEZONE environment default applies.
    try:
        from app.db.session import SessionLocal
        from app.services.clinic_settings import get_clinic_settings

        with SessionLocal() as db:
            set_clinic_timezone(get_clinic_settings(db).timezone)
            db.commit()
    except Exception:
        logger.exception("Could not load the clinic timezone from settings; using the environment default")
    yield


_is_prod = settings.ENVIRONMENT == "production"
app = FastAPI(
    lifespan=lifespan,
    title=settings.PROJECT_NAME,
    docs_url=None if _is_prod else "/docs",
    redoc_url=None,
    openapi_url=None if _is_prod else "/openapi.json",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.BACKEND_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    if _is_prod:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # The exception_handler below already logged the full traceback and
        # returned a response - Starlette's BaseHTTPMiddleware re-raises the
        # original exception here anyway once that response has been sent, so
        # this is just a duration breadcrumb, not a second incident to log.
        duration_ms = (time.perf_counter() - start) * 1000
        logger.warning(
            "%s %s -> 500 after %.1fms (see unhandled error above)",
            request.method, request.url.path, duration_ms,
        )
        raise

    duration_ms = (time.perf_counter() - start) * 1000
    logger.info(
        "%s %s -> %d (%.1fms)", request.method, request.url.path, response.status_code, duration_ms
    )
    return response


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Catch-all for anything a route/AI call didn't handle itself (DB drops,
    unexpected None, etc). Without this, Starlette's default 500 handling can
    surface internals to the client; this logs the full trace server-side and
    sends back a generic message instead. Registering for `Exception` doesn't
    shadow `HTTPException` or validation-error responses - Starlette resolves
    handlers by walking the exception's MRO and picks the most specific match,
    so those keep using FastAPI's own handlers."""
    logger.exception("%s %s -> unhandled error", request.method, request.url.path)
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={"detail": "Something went wrong on our end. Please try again."},
    )


app.include_router(health.router, prefix="/api")
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(staff.router, prefix="/api/staff", tags=["staff"])
app.include_router(audit.router, prefix="/api/audit-logs", tags=["audit"])
app.include_router(owners.router, prefix="/api/owners", tags=["owners"])
app.include_router(pets.router, prefix="/api/pets", tags=["pets"])
app.include_router(appointments.router, prefix="/api/appointments", tags=["appointments"])
app.include_router(invoices.router, prefix="/api/invoices", tags=["invoices"])
app.include_router(knowledge.router, prefix="/api/knowledge", tags=["knowledge"])
app.include_router(triage.router, prefix="/api/triage", tags=["triage"])
app.include_router(assistant.router, prefix="/api/assistant", tags=["assistant"])
app.include_router(prescriptions.router, prefix="/api/appointments", tags=["prescriptions"])
app.include_router(catalog.services_router, prefix="/api/services", tags=["price list"])
app.include_router(catalog.medications_router, prefix="/api/medications", tags=["medications"])
app.include_router(clinic_settings_api.router, prefix="/api/settings", tags=["settings"])
app.include_router(records.router, prefix="/api/pets", tags=["records"])
app.include_router(reminders.router, prefix="/api/reminders", tags=["reminders"])
app.include_router(imports.router, prefix="/api/import", tags=["import"])
app.include_router(rooms.router, prefix="/api/rooms", tags=["rooms"])
app.include_router(calendar.router, prefix="/api/calendar", tags=["calendar"])
app.include_router(booking.router, prefix="/api/booking", tags=["booking"])
app.include_router(insights.router, prefix="/api/insights", tags=["insights"])
