import csv
import io
import re
from datetime import datetime

from fastapi import APIRouter, Request, Form, Depends, Query
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from database import get_db
from models import Event, Registration
from auth import get_current_organizer

router = APIRouter(tags=["events"])
templates = Jinja2Templates(directory="templates")


def no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


def safe_filename(title: str) -> str:
    # BUG-L6 + BUG-E1: strip special chars, limit to 50 chars
    clean = re.sub(r'[^\w\s-]', '', title)
    clean = re.sub(r'\s+', '_', clean.strip())
    return clean[:50] or "event"


# ── Dashboard ──────────────────────────────────────────────────────────────────

@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(
    request: Request,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    events = (
        db.query(Event)
        .filter(Event.organizer_id == organizer.id)   # is_deleted filter removed
        .order_by(Event.created_at.desc())
        .all()
    )
    for event in events:
        event.total = db.query(Registration).filter(
            Registration.event_id == event.id
        ).count()
        event.checked = db.query(Registration).filter(
            Registration.event_id == event.id,
            Registration.checked_in == True,
        ).count()
        event.unpaid = db.query(Registration).filter(
            Registration.event_id == event.id,
            Registration.payment_status == "unpaid",
        ).count()
        event.paid = db.query(Registration).filter(
        Registration.event_id == event.id,
        Registration.payment_status == "paid",
        ).count()

    success = request.query_params.get("success")
    success_messages = {
        "event_updated":   "Event updated successfully.",
        "event_cancelled": "Event cancelled. All attendee data is preserved.",
        "event_created":   "Event created successfully.",
    }

    response = templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "organizer": organizer,
            "events": events,
            "success": success_messages.get(success),
        },
    )
    no_cache(response)
    return response


# ── Create event ───────────────────────────────────────────────────────────────

@router.get("/events/create", response_class=HTMLResponse)
def create_event_page(
    request: Request,
    organizer=Depends(get_current_organizer),
):
    return templates.TemplateResponse(
        "create_event.html", {"request": request, "organizer": organizer}
    )


@router.post("/events/create")
def create_event(
    request: Request,
    title: str = Form(...),
    description: str = Form(""),
    date: str = Form(...),
    venue: str = Form(""),
    capacity: int = Form(...),
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    errors = []

    if not title.strip():
        errors.append("Event title cannot be empty.")
    if len(title.strip()) > 200:
        errors.append("Event title cannot exceed 200 characters.")
    if capacity < 1:
        errors.append("Capacity must be at least 1.")
    if capacity > 100000:
        errors.append("Capacity cannot exceed 100,000.")

    try:
        event_date = datetime.fromisoformat(date)
        if event_date < datetime.now():
            errors.append("Event date and time cannot be in the past.")
    except ValueError:
        errors.append("Invalid date format.")
        event_date = None

    if errors:
        return templates.TemplateResponse(
            "create_event.html",
            {
                "request": request,
                "organizer": organizer,
                "errors": errors,
                "form": {
                    "title": title, "description": description,
                    "venue": venue, "capacity": capacity,
                },
            },
        )

    event = Event(
        organizer_id=organizer.id,
        title=title.strip(),
        description=description.strip(),
        date=event_date,
        venue=venue.strip(),
        capacity=capacity,
    )
    db.add(event)
    db.commit()
    return RedirectResponse(url="/dashboard?success=event_created", status_code=303)


# ── Edit event ─────────────────────────────────────────────────────────────────

@router.get("/events/{event_id}/edit", response_class=HTMLResponse)
def edit_event_page(
    request: Request,
    event_id: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
        Event.is_deleted == False,
    ).first()
    if not event:
        return RedirectResponse(url="/dashboard", status_code=303)

    return templates.TemplateResponse(
        "edit_event.html",
        {"request": request, "organizer": organizer, "event": event},
    )


@router.post("/events/{event_id}/edit")
def edit_event(
    request: Request,
    event_id: str,
    title: str = Form(...),
    description: str = Form(""),
    date: str = Form(...),
    venue: str = Form(""),
    capacity: int = Form(...),
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
        Event.is_deleted == False,
    ).first()
    if not event:
        return RedirectResponse(url="/dashboard", status_code=303)

    errors = []

    if not title.strip():
        errors.append("Event title cannot be empty.")
    if len(title.strip()) > 200:
        errors.append("Event title cannot exceed 200 characters.")

    current_count = db.query(Registration).filter(
        Registration.event_id == event_id
    ).count()

    if capacity < 1:
        errors.append("Capacity must be at least 1.")
    elif capacity < current_count:
        errors.append(
            f"Capacity cannot be less than current registrations ({current_count} registered)."
        )
    if capacity > 100000:
        errors.append("Capacity cannot exceed 100,000.")

    try:
        event_date = datetime.fromisoformat(date)
        if event_date < datetime.now():
            # BUG-L5: friendlier message when original date already in past
            if event.date < datetime.now():
                errors.append(
                    "This event's original date has already passed. "
                    "Please set a new future date to save changes."
                )
            else:
                errors.append("Event date and time cannot be in the past.")
    except ValueError:
        errors.append("Invalid date format.")
        event_date = None

    if errors:
        return templates.TemplateResponse(
            "edit_event.html",
            {
                "request": request,
                "organizer": organizer,
                "event": event,
                "errors": errors,
                "form": {
                    "title": title,
                    "description": description,
                    "venue": venue,
                    "capacity": capacity,
                    "date": date,
                },
            },
        )

    event.title = title.strip()
    event.description = description.strip()
    event.date = event_date
    event.venue = venue.strip()
    event.capacity = capacity
    db.commit()

    return RedirectResponse(url="/dashboard?success=event_updated", status_code=303)


# ── Soft delete / cancel event ─────────────────────────────────────────────────

@router.post("/events/{event_id}/delete")
def delete_event(
    event_id: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
    ).first()
    if event:
        event.is_deleted = True
        event.is_active = False
        db.commit()
    return RedirectResponse(url="/dashboard?success=event_cancelled", status_code=303)


# ── Duplicate event ────────────────────────────────────────────────────────────

@router.post("/events/{event_id}/duplicate")
def duplicate_event(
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

    # BUG-C3: do NOT copy the date — set a placeholder 7 days from now
    # so organizer is forced to set a real future date on the edit page
    from datetime import timedelta
    placeholder_date = datetime.now() + timedelta(days=7)

    new_event = Event(
        organizer_id=organizer.id,
        title=f"{event.title} (Copy)",
        description=event.description,
        date=placeholder_date,
        venue=event.venue,
        capacity=event.capacity,
        is_active=False,
    )
    db.add(new_event)
    db.commit()
    return RedirectResponse(url=f"/events/{new_event.id}/edit", status_code=303)


# ── Toggle event active/closed ─────────────────────────────────────────────────

@router.post("/events/{event_id}/toggle")
def toggle_event(
    event_id: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    # BUG-L1: do not allow toggling a cancelled/deleted event
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
        Event.is_deleted == False,       # ← fix
    ).first()
    if event:
        event.is_active = not event.is_active
        db.commit()
    return RedirectResponse(url="/dashboard", status_code=303)


# ── Attendance page ────────────────────────────────────────────────────────────

@router.get("/events/{event_id}/attendance", response_class=HTMLResponse)
def attendance(
    request: Request,
    event_id: str,
    q: str = Query(default=""),
    filter_by: str = Query(default="all"),
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
    ).first()
    if not event:
        return RedirectResponse(url="/dashboard", status_code=303)

    query = db.query(Registration).filter(Registration.event_id == event_id)

    if q:
        search = f"%{q.lower()}%"
        query = query.filter(
            Registration.name.ilike(search) | Registration.phone.ilike(search)
        )
    if filter_by == "unpaid":
        query = query.filter(Registration.payment_status == "unpaid")
    elif filter_by == "checked":
        query = query.filter(Registration.checked_in == True)
    elif filter_by == "unchecked":
        query = query.filter(Registration.checked_in == False)

    registrations = query.order_by(Registration.created_at.desc()).all()

    total   = db.query(Registration).filter(Registration.event_id == event_id).count()
    checked = db.query(Registration).filter(
        Registration.event_id == event_id, Registration.checked_in == True
    ).count()
    unpaid  = db.query(Registration).filter(
        Registration.event_id == event_id, Registration.payment_status == "unpaid"
    ).count()
    paid = db.query(Registration).filter(
        Registration.event_id == event_id, Registration.payment_status == "paid"
    ).count()

    success = request.query_params.get("success")
    success_messages = {
        "attendee_added":   "Attendee added successfully.",
        "attendee_removed": "Attendee removed.",
    }

    response = templates.TemplateResponse(
        "attendance.html",
        {
            "request":       request,
            "organizer":     organizer,
            "event":         event,
            "registrations": registrations,
            "q":             q,
            "filter_by":     filter_by,
            "total":         total,
            "checked":       checked,
            "unpaid":        unpaid,
            "paid":          paid,
            "spots_left":    max(0, event.capacity - total),
            "success":       success_messages.get(success),
            # BUG-L2: pass deleted flag so template can show warning
            "is_cancelled":  event.is_deleted,
        },
    )
    no_cache(response)
    return response


@router.get("/events/{event_id}/detail", response_class=HTMLResponse)
def event_detail_redirect(event_id: str):
    return RedirectResponse(url=f"/events/{event_id}/attendance", status_code=301)


# ── Add attendee manually ──────────────────────────────────────────────────────

@router.post("/events/{event_id}/registrations/add")
def add_attendee(
    request: Request,
    event_id: str,
    name: str = Form(...),
    phone: str = Form(...),
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
    ).first()
    if not event:
        return RedirectResponse(url="/dashboard", status_code=303)

    name  = name.strip()
    phone = phone.strip()

    errors = []

    # BUG-L9: check capacity first before duplicate phone
    total = db.query(Registration).filter(Registration.event_id == event_id).count()
    if total >= event.capacity:
        errors.append("Event is at full capacity.")

    if not name:
        errors.append("Name cannot be empty.")
    if not phone.isdigit() or len(phone) != 10:
        errors.append("Phone must be exactly 10 digits.")

    if not errors:
        existing = db.query(Registration).filter(
            Registration.event_id == event_id,
            Registration.phone == phone,
        ).first()
        if existing:
            errors.append("This phone number is already registered for this event.")

    if errors:
        registrations = db.query(Registration).filter(
            Registration.event_id == event_id
        ).order_by(Registration.created_at.desc()).all()
        checked = sum(1 for r in registrations if r.checked_in)
        unpaid  = sum(1 for r in registrations if r.payment_status == "unpaid")
        # BUG-C1: was "request": Request (class) — fixed to request (instance)
        return templates.TemplateResponse(
            "attendance.html",
            {
                "request":       request,
                "organizer":     organizer,
                "event":         event,
                "registrations": registrations,
                "q":             "",
                "filter_by":     "all",
                "total":         total,
                "checked":       checked,
                "unpaid":        unpaid,
                "spots_left":    max(0, event.capacity - total),
                "add_error":     errors[0],
                "is_cancelled":  event.is_deleted,
            },
        )

    reg = Registration(
        event_id=event_id,
        name=name,
        phone=phone,
        payment_status="paid",
        checked_in=False,
    )
    db.add(reg)
    db.commit()
    return RedirectResponse(
        url=f"/events/{event_id}/attendance?success=attendee_added", status_code=303
    )


# ── Remove attendee ────────────────────────────────────────────────────────────

@router.post("/events/{event_id}/registrations/{reg_id}/remove")
def remove_attendee(
    event_id: str,
    reg_id: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
    ).first()
    if not event:
        return RedirectResponse(url="/dashboard", status_code=303)

    reg = db.query(Registration).filter(
        Registration.id == reg_id,
        Registration.event_id == event_id,
    ).first()
    if reg:
        db.delete(reg)
        db.commit()
    return RedirectResponse(
        url=f"/events/{event_id}/attendance?success=attendee_removed", status_code=303
    )


# ── CSV Export ─────────────────────────────────────────────────────────────────

@router.get("/events/{event_id}/export")
def export_csv(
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

    registrations = (
        db.query(Registration)
        .filter(Registration.event_id == event_id)
        .order_by(Registration.created_at)
        .all()
    )

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["S.No", "Name", "Phone", "Payment Status", "Checked In", "Registered At"])
    for i, reg in enumerate(registrations, start=1):
        writer.writerow([
            i, reg.name, reg.phone, reg.payment_status,
            "Yes" if reg.checked_in else "No",
            reg.created_at.strftime("%d %b %Y %I:%M %p"),
        ])

    output.seek(0)
    # BUG-L6 + BUG-E1: safe filename, max 50 chars
    filename = f"{safe_filename(event.title)}_attendees.csv"
    csv_bytes = "\ufeff" + output.getvalue()

    return StreamingResponse(
        io.BytesIO(csv_bytes.encode("utf-8")),
        media_type="text/csv; charset=utf-8-sig",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


# ── Manual pay ─────────────────────────────────────────────────────────────────

@router.post("/events/{event_id}/registrations/{reg_id}/pay")
def manual_pay(
    event_id: str,
    reg_id: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
    ).first()
    if not event:
        return RedirectResponse(url="/dashboard", status_code=303)

    reg = db.query(Registration).filter(
        Registration.id == reg_id,
        Registration.event_id == event_id,
    ).first()
    if reg:
        reg.payment_status = "paid"
        db.commit()
    return RedirectResponse(url=f"/events/{event_id}/attendance", status_code=303)


# ── Manual check-in toggle ─────────────────────────────────────────────────────

@router.post("/events/{event_id}/registrations/{reg_id}/checkin")
def manual_checkin(
    event_id: str,
    reg_id: str,
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    event = db.query(Event).filter(
        Event.id == event_id,
        Event.organizer_id == organizer.id,
    ).first()
    if not event:
        return RedirectResponse(url="/dashboard", status_code=303)

    reg = db.query(Registration).filter(
        Registration.id == reg_id,
        Registration.event_id == event_id,
    ).first()
    if reg:
        # BUG-L3: block check-in if attendee is unpaid
        if not reg.checked_in and reg.payment_status == "unpaid":
            # redirect back with an error message
            return RedirectResponse(
                url=f"/events/{event_id}/attendance?error=unpaid_checkin",
                status_code=303,
            )
        reg.checked_in = not reg.checked_in
        db.commit()
    return RedirectResponse(url=f"/events/{event_id}/attendance", status_code=303)