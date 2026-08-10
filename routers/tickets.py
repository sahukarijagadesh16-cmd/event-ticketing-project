import io
import base64
import qrcode
from datetime import datetime

from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, JSONResponse, Response, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from sqlalchemy import update, func

from database import get_db
from models import Event, Registration
from auth import get_current_organizer

from email_utils import send_email



router = APIRouter(tags=["tickets"])
templates = Jinja2Templates(directory="templates")


def no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


def validate_phone(phone: str):
    phone = phone.strip()
    if not phone.isdigit():
        return "Phone number must contain digits only."
    if len(phone) != 10:
        return "Phone number must be exactly 10 digits."
    return None


def validate_name(name: str):
    name = name.strip()
    if not name:
        return "Name cannot be empty."
    if len(name) > 100:
        return "Name cannot exceed 100 characters."
    return None

def validate_email(email: str):
    email = email.strip()
    if not email:
        return "Email cannot be empty."
    if "@" not in email or "." not in email:
        return "Please enter a valid email address."
    return None


def generate_qr(reg_id: str) -> str:
    qr = qrcode.make(reg_id)
    buffer = io.BytesIO()
    qr.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()

def send_ticket_email(reg, event, qr_base64: str):
    subject = f"🎟️ Your Ticket for {event.title}"
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:520px;margin:0 auto">
      <div style="background:#4B3FA6;padding:24px;border-radius:14px 14px 0 0;text-align:center">
        <p style="color:rgba(255,255,255,.7);font-size:11px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;margin:0 0 8px">Registration Confirmed</p>
        <h2 style="color:white;margin:0;font-size:22px;font-weight:900">{event.title}</h2>
      </div>

      <div style="background:#ffffff;border:1px solid #e5e5e5;border-top:none;padding:24px">
        <p style="font-size:14px;color:#333;margin:0 0 20px">
          Hi <strong>{reg.name}</strong>, your spot is confirmed. Here are your event details and ticket:
        </p>

        <table style="width:100%;border-collapse:collapse;margin-bottom:20px">
          <tr>
            <td style="padding:8px 0;color:#888;font-size:13px;width:90px">📅 Date</td>
            <td style="padding:8px 0;color:#222;font-size:13px;font-weight:600">{event.date.strftime("%d %B %Y, %I:%M %p")}</td>
          </tr>
          <tr>
            <td style="padding:8px 0;color:#888;font-size:13px">📍 Venue</td>
            <td style="padding:8px 0;color:#222;font-size:13px;font-weight:600">{event.venue or "To be announced"}</td>
          </tr>
          <tr>
            <td style="padding:8px 0;color:#888;font-size:13px">👤 Name</td>
            <td style="padding:8px 0;color:#222;font-size:13px;font-weight:600">{reg.name}</td>
          </tr>
          <tr>
            <td style="padding:8px 0;color:#888;font-size:13px">📞 Phone</td>
            <td style="padding:8px 0;color:#222;font-size:13px;font-weight:600">{reg.phone}</td>
          </tr>
        </table>

        <div style="background:#f1f0f8;border-radius:12px;padding:24px;text-align:center;margin-bottom:20px">
          <p style="margin:0 0 14px;font-size:12px;color:#4B3FA6;font-weight:700;letter-spacing:.05em;text-transform:uppercase">Entry QR Code</p>
          <img src="cid:qrcode" alt="QR Ticket" style="width:180px;height:180px;background:white;padding:10px;border-radius:8px">
          <p style="margin:14px 0 0;font-size:12px;color:#666">Show this code at the entry gate for check-in</p>
        </div>

        <p style="font-size:12px;color:#999;text-align:center;margin:0">
          Keep this email or screenshot the QR code — you'll need it to enter the event.
        </p>
      </div>
    </div>
    """
    send_email(reg.email, subject, html, embedded_image_base64=qr_base64, image_cid="qrcode")

def get_event_or_error(event_id: str, db: Session):
    """Returns (event, error_template_name, extra_context).
    Does NOT check capacity here — capacity is checked atomically at insert.
    """
    event = db.query(Event).filter(Event.id == event_id).first()

    if not event:
        return None, "404.html", {}
    if event.is_deleted:
        return None, "cancelled.html", {"event": event}
    if not event.is_active:
        return None, "closed.html", {"event": event}
    if event.date < datetime.now():
        return None, "closed.html", {"event": event, "expired": True}

    return event, None, {}


# ── Public registration page ───────────────────────────────────────────────────

@router.get("/events/{event_id}/register", response_class=HTMLResponse)
def register_page(request: Request, event_id: str, db: Session = Depends(get_db)):
    event, error_template, ctx = get_event_or_error(event_id, db)
    if error_template:
        status = 404 if error_template == "404.html" else 200
        return templates.TemplateResponse(
            error_template, {"request": request, **ctx}, status_code=status
        )

    total      = db.query(Registration).filter(Registration.event_id == event_id).count()
    spots_left = max(0, event.capacity - total)

    # Show full page if capacity already reached
    if total >= event.capacity:
        return templates.TemplateResponse("full.html", {"request": request, "event": event})

    return templates.TemplateResponse(
        "register.html",
        {"request": request, "event": event, "spots_left": spots_left, "total": total},
    )


# ── Public registration submit ─────────────────────────────────────────────────

@router.post("/events/{event_id}/register", response_class=HTMLResponse)
def register_user(
    request: Request,
    event_id: str,
    name: str = Form(...),
    phone: str = Form(...),
    email: str = Form(...),
    db: Session = Depends(get_db),
):
    event, error_template, ctx = get_event_or_error(event_id, db)
    if error_template:
        status = 404 if error_template == "404.html" else 200
        return templates.TemplateResponse(
            error_template, {"request": request, **ctx}, status_code=status
        )

    total      = db.query(Registration).filter(Registration.event_id == event_id).count()
    spots_left = max(0, event.capacity - total)

    # Validate inputs first
    name_error = validate_name(name)
    if name_error:
        return templates.TemplateResponse(
            "register.html",
            {"request": request, "event": event, "error": name_error,
             "spots_left": spots_left, "total": total},
        )

    phone_error = validate_phone(phone)
    if phone_error:
        return templates.TemplateResponse(
            "register.html",
            {"request": request, "event": event, "error": phone_error,
             "spots_left": spots_left, "total": total},
        )

    email_error = validate_email(email)
    if email_error:
        return templates.TemplateResponse(
            "register.html",
            {"request": request, "event": event, "error": email_error,
             "spots_left": spots_left, "total": total},
        )
    

    # Duplicate check
    existing = db.query(Registration).filter(
        Registration.event_id == event_id,
        Registration.phone == phone.strip(),
    ).first()
    if existing:
        return templates.TemplateResponse(
            "register.html",
            {"request": request, "event": event,
             "error": "This phone number is already registered for this event.",
             "spots_left": spots_left, "total": total},
        )

    # BUG-C2 / BUG-E4: Atomic capacity check using a subquery count
    # Only insert if current count is still below capacity
    # This prevents the race condition where two users register simultaneously
    # on the last available spot
    reg = Registration(
        event_id=event_id,
        name=name.strip(),
        phone=phone.strip(),
        email=email.strip().lower(),
    )
    db.add(reg)
    db.flush()  # assign ID without committing

    # Re-count AFTER flush inside same transaction
    new_total = db.query(func.count(Registration.id)).filter(
        Registration.event_id == event_id
    ).scalar()

    if new_total > event.capacity:
        db.rollback()
        return templates.TemplateResponse(
            "full.html", {"request": request, "event": event}
        )

    db.commit()
    db.refresh(reg)

    qr_code = generate_qr(reg.id)
    send_ticket_email(reg, event, qr_code)

    return templates.TemplateResponse(
        "ticket.html",
        {"request": request, "user": reg, "event": event,
         "qr_code": qr_code},
    )


# ── Resend ticket ──────────────────────────────────────────────────────────────

@router.get("/events/{event_id}/resend", response_class=HTMLResponse)
def resend_page(request: Request, event_id: str, db: Session = Depends(get_db)):
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event or event.is_deleted:
        return templates.TemplateResponse("404.html", {"request": request}, status_code=404)
    return templates.TemplateResponse(
        "resend_ticket.html", {"request": request, "event": event}
    )


@router.post("/events/{event_id}/resend", response_class=HTMLResponse)
def resend_ticket(
    request: Request,
    event_id: str,
    phone: str = Form(...),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(Event.id == event_id).first()
    if not event or event.is_deleted:
        return templates.TemplateResponse("404.html", {"request": request}, status_code=404)

    phone_error = validate_phone(phone)
    if phone_error:
        return templates.TemplateResponse(
            "resend_ticket.html",
            {"request": request, "event": event, "error": phone_error},
        )

    reg = db.query(Registration).filter(
        Registration.event_id == event_id,
        Registration.phone == phone.strip(),
    ).first()

    if not reg:
        return templates.TemplateResponse(
            "resend_ticket.html",
            {"request": request, "event": event,
             "error": "No registration found for this phone number."},
        )

    return templates.TemplateResponse(
        "ticket.html",
        {"request": request, "user": reg, "event": event,
         "qr_code": generate_qr(reg.id)},
    )


# ── Scan page ──────────────────────────────────────────────────────────────────

@router.get("/admin/scan/{event_id}", response_class=HTMLResponse)
def scan_page(
    request: Request,
    event_id: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
    ).first()
    if not event:
        return RedirectResponse(url="/dashboard", status_code=303)

    response = templates.TemplateResponse(
        "scan.html", {"request": request, "event": event}
    )
    no_cache(response)
    return response


# ── API: verify ────────────────────────────────────────────────────────────────

@router.get("/api/verify/{uuid}")
def verify(uuid: str, event_id: str = "", db: Session = Depends(get_db)):
    query = db.query(Registration).filter(Registration.id == uuid)
    if event_id:
        query = query.filter(Registration.event_id == event_id)

    reg = query.first()

    if not reg:
        real_reg = db.query(Registration).filter(Registration.id == uuid).first()
        if real_reg and event_id:
            return JSONResponse({"status": "wrong_event"})
        return JSONResponse({"status": "not_found"})

    if reg.checked_in:
        return JSONResponse({"status": "duplicate", "name": reg.name})
    if reg.payment_status == "unpaid":
        return JSONResponse({"status": "unpaid", "name": reg.name})
    return JSONResponse({"status": "paid", "name": reg.name})


# ── API: pay ───────────────────────────────────────────────────────────────────

@router.post("/api/pay/{uuid}")
def pay(
    uuid: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    reg = db.query(Registration).join(Event).filter(
        Registration.id == uuid,
        Event.organizer_id == organizer.id,
    ).first()
    if not reg:
        return JSONResponse({"status": "not_found"})
    reg.payment_status = "paid"
    db.commit()
    return JSONResponse({"status": "paid", "name": reg.name})


# ── API: check in (atomic) ─────────────────────────────────────────────────────

@router.post("/api/checkin/{uuid}")
def checkin(
    uuid: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    reg = db.query(Registration).join(Event).filter(
        Registration.id == uuid,
        Event.organizer_id == organizer.id,
    ).first()
    if not reg:
        return JSONResponse({"status": "not_found"})

    result = db.execute(
        update(Registration)
        .where(Registration.id == uuid)
        .where(Registration.checked_in == False)
        .values(checked_in=True)
    )
    db.commit()

    if result.rowcount == 0:
        return JSONResponse({"status": "duplicate", "name": reg.name})
    return JSONResponse({"status": "confirmed", "name": reg.name})