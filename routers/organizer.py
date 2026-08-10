import random
from datetime import datetime, timedelta
from collections import defaultdict

from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from database import get_db
from models import Organizer
from auth import hash_password, verify_password, create_access_token, get_current_organizer
from email_utils import send_email

router = APIRouter(prefix="/auth", tags=["auth"])
templates = Jinja2Templates(directory="templates")

login_attempts: dict = defaultdict(lambda: {"count": 0, "locked_until": None})
MAX_ATTEMPTS = 5
LOCKOUT_MINUTES = 5


def no_cache(response: Response):
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    return response


def generate_otp() -> str:
    return str(random.randint(100000, 999999))


def send_otp_email(to_email: str, name: str, otp: str):
    subject = "Your EventFlow Verification Code"
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:480px;margin:0 auto">
      <h2 style="color:#4B3FA6">Verify your email</h2>
      <p>Hi {name},</p>
      <p>Your EventFlow verification code is:</p>
      <div style="font-size:32px;font-weight:900;letter-spacing:6px;background:#f1f0f8;padding:16px;text-align:center;border-radius:10px;color:#4B3FA6">{otp}</div>
      <p style="color:#666;font-size:13px;margin-top:16px">This code expires in 10 minutes. If you didn't request this, you can ignore this email.</p>
    </div>
    """
    send_email(to_email, subject, html)


def send_reset_otp_email(to_email: str, name: str, otp: str):
    subject = "Your EventFlow Password Reset Code"
    html = f"""
    <div style="font-family:Arial,sans-serif;max-width:480px;margin:0 auto">
      <h2 style="color:#4B3FA6">Reset your password</h2>
      <p>Hi {name},</p>
      <p>Your password reset code is:</p>
      <div style="font-size:32px;font-weight:900;letter-spacing:6px;background:#f1f0f8;padding:16px;text-align:center;border-radius:10px;color:#4B3FA6">{otp}</div>
      <p style="color:#666;font-size:13px;margin-top:16px">This code expires in 10 minutes. If you didn't request a password reset, you can safely ignore this email.</p>
    </div>
    """
    send_email(to_email, subject, html)


# ── Signup ─────────────────────────────────────────────────────────────────────

@router.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request):
    return templates.TemplateResponse("signup.html", {"request": request})


@router.post("/signup")
def signup(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    if len(password) < 6:
        return templates.TemplateResponse(
            "signup.html",
            {"request": request, "error": "Password must be at least 6 characters."},
        )
    if not name.strip():
        return templates.TemplateResponse(
            "signup.html",
            {"request": request, "error": "Name cannot be empty."},
        )
    if "@" not in email or "." not in email:
        return templates.TemplateResponse(
            "signup.html",
            {"request": request, "error": "Please enter a valid email address."},
        )
    existing = db.query(Organizer).filter(Organizer.email == email).first()
    if existing:
        return templates.TemplateResponse(
            "signup.html",
            {"request": request, "error": "Email already registered."},
        )

    email = email.strip().lower()
    otp = generate_otp()

    organizer = Organizer(
        name=name.strip(),
        email=email,
        hashed_password=hash_password(password),
        is_verified=False,
        otp_code=otp,
        otp_expires_at=datetime.now() + timedelta(minutes=10),
    )
    db.add(organizer)
    db.commit()

    send_otp_email(email, organizer.name, otp)

    return RedirectResponse(url=f"/auth/verify-otp?email={email}", status_code=303)


# ── Signup email verification (OTP) ─────────────────────────────────────────────

@router.get("/verify-otp", response_class=HTMLResponse)
def verify_otp_page(request: Request, email: str = ""):
    return templates.TemplateResponse(
        "verify_otp.html", {"request": request, "email": email}
    )


@router.post("/verify-otp")
def verify_otp(
    request: Request,
    email: str = Form(...),
    otp: str = Form(...),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    organizer = db.query(Organizer).filter(Organizer.email == email).first()

    if not organizer:
        return templates.TemplateResponse(
            "verify_otp.html",
            {"request": request, "email": email, "error": "Account not found."},
        )
    if organizer.is_verified:
        return RedirectResponse(url="/auth/login", status_code=303)
    if not organizer.otp_code or organizer.otp_expires_at < datetime.now():
        return templates.TemplateResponse(
            "verify_otp.html",
            {"request": request, "email": email,
             "error": "Code expired. Please request a new one."},
        )
    if otp.strip() != organizer.otp_code:
        return templates.TemplateResponse(
            "verify_otp.html",
            {"request": request, "email": email, "error": "Incorrect code."},
        )

    organizer.is_verified = True
    organizer.otp_code = None
    organizer.otp_expires_at = None
    db.commit()

    return RedirectResponse(url="/auth/login?verified=1", status_code=303)


@router.post("/resend-otp")
def resend_otp(email: str = Form(...), db: Session = Depends(get_db)):
    email = email.strip().lower()
    organizer = db.query(Organizer).filter(Organizer.email == email).first()
    if organizer and not organizer.is_verified:
        otp = generate_otp()
        organizer.otp_code = otp
        organizer.otp_expires_at = datetime.now() + timedelta(minutes=10)
        db.commit()
        send_otp_email(email, organizer.name, otp)
    return RedirectResponse(url=f"/auth/verify-otp?email={email}", status_code=303)


# ── Forgot password ──────────────────────────────────────────────────────────

@router.get("/forgot-password", response_class=HTMLResponse)
def forgot_password_page(request: Request):
    return templates.TemplateResponse("forgot_password.html", {"request": request})


@router.post("/forgot-password")
def forgot_password(
    request: Request,
    email: str = Form(...),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    organizer = db.query(Organizer).filter(Organizer.email == email).first()

    generic_success = "If that email is registered, a reset code has been sent."

    if organizer:
        otp = generate_otp()
        organizer.reset_otp = otp
        organizer.reset_otp_expires_at = datetime.now() + timedelta(minutes=10)
        db.commit()
        send_reset_otp_email(email, organizer.name, otp)

    return templates.TemplateResponse(
        "forgot_password.html",
        {"request": request, "success": generic_success, "email_sent_to": email},
    )


@router.get("/reset-password", response_class=HTMLResponse)
def reset_password_page(request: Request, email: str = ""):
    return templates.TemplateResponse(
        "reset_password.html", {"request": request, "email": email}
    )


@router.post("/reset-password")
def reset_password(
    request: Request,
    email: str = Form(...),
    otp: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    organizer = db.query(Organizer).filter(Organizer.email == email).first()

    if not organizer or not organizer.reset_otp:
        return templates.TemplateResponse(
            "reset_password.html",
            {"request": request, "email": email, "error": "Invalid or expired request."},
        )
    if organizer.reset_otp_expires_at < datetime.now():
        return templates.TemplateResponse(
            "reset_password.html",
            {"request": request, "email": email,
             "error": "Code expired. Please request a new one."},
        )
    if otp.strip() != organizer.reset_otp:
        return templates.TemplateResponse(
            "reset_password.html",
            {"request": request, "email": email, "error": "Incorrect code."},
        )
    if len(new_password) < 6:
        return templates.TemplateResponse(
            "reset_password.html",
            {"request": request, "email": email,
             "error": "Password must be at least 6 characters."},
        )
    if new_password != confirm_password:
        return templates.TemplateResponse(
            "reset_password.html",
            {"request": request, "email": email, "error": "Passwords do not match."},
        )

    organizer.hashed_password = hash_password(new_password)
    organizer.reset_otp = None
    organizer.reset_otp_expires_at = None
    db.commit()

    return RedirectResponse(url="/auth/login?reset=1", status_code=303)


# ── Login ──────────────────────────────────────────────────────────────────────

@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    registered = request.query_params.get("registered")
    verified = request.query_params.get("verified")
    reset = request.query_params.get("reset")
    success = None
    if reset:
        success = "Password reset successful! Please log in."
    elif verified:
        success = "Email verified! Please log in."
    elif registered:
        success = "Account created! Please log in."
    return templates.TemplateResponse(
        "login.html",
        {"request": request, "success": success},
    )


@router.post("/login")
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    attempt_data = login_attempts[email]

    if attempt_data["locked_until"] and datetime.now() < attempt_data["locked_until"]:
        remaining = (attempt_data["locked_until"] - datetime.now()).seconds // 60 + 1
        return templates.TemplateResponse(
            "login.html",
            {"request": request,
             "error": f"Too many failed attempts. Try again in {remaining} minute(s)."},
        )

    organizer = db.query(Organizer).filter(Organizer.email == email).first()

    if organizer and not organizer.is_verified:
        return templates.TemplateResponse(
            "login.html",
            {"request": request,
             "error": "Please verify your email before logging in.",
             "unverified_email": email},
        )

    if not organizer or not verify_password(password, organizer.hashed_password):
        attempt_data["count"] += 1
        if attempt_data["count"] >= MAX_ATTEMPTS:
            attempt_data["locked_until"] = datetime.now() + timedelta(minutes=LOCKOUT_MINUTES)
            attempt_data["count"] = 0
            return templates.TemplateResponse(
                "login.html",
                {"request": request,
                 "error": f"Too many failed attempts. Account locked for {LOCKOUT_MINUTES} minutes."},
            )
        remaining_attempts = MAX_ATTEMPTS - attempt_data["count"]
        return templates.TemplateResponse(
            "login.html",
            {"request": request,
             "error": f"Invalid email or password. {remaining_attempts} attempt(s) remaining."},
        )

    login_attempts[email] = {"count": 0, "locked_until": None}
    token = create_access_token({"sub": organizer.id})
    response = RedirectResponse(url="/dashboard", status_code=303)
    response.set_cookie(
        key="access_token", value=token,
        httponly=True, max_age=86400, samesite="lax",
    )
    no_cache(response)
    return response


# ── Logout ─────────────────────────────────────────────────────────────────────

@router.get("/logout")
def logout():
    response = RedirectResponse(url="/auth/login", status_code=303)
    response.delete_cookie("access_token")
    no_cache(response)
    return response


# ── Profile — view + edit name ─────────────────────────────────────────────────

@router.get("/profile", response_class=HTMLResponse)
def profile_page(
    request: Request,
    organizer=Depends(get_current_organizer),
):
    response = templates.TemplateResponse(
        "profile.html", {"request": request, "organizer": organizer}
    )
    no_cache(response)
    return response


@router.post("/profile")
def update_profile(
    request: Request,
    name: str = Form(...),
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    if not name.strip():
        return templates.TemplateResponse(
            "profile.html",
            {"request": request, "organizer": organizer,
             "error": "Name cannot be empty."},
        )
    if len(name.strip()) > 100:
        return templates.TemplateResponse(
            "profile.html",
            {"request": request, "organizer": organizer,
             "error": "Name cannot exceed 100 characters."},
        )
    organizer.name = name.strip()
    db.commit()
    return templates.TemplateResponse(
        "profile.html",
        {"request": request, "organizer": organizer,
         "success": "Name updated successfully."},
    )


# ── Change password ────────────────────────────────────────────────────────────

@router.post("/change-password")
def change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    organizer=Depends(get_current_organizer),
    db: Session = Depends(get_db),
):
    if not verify_password(current_password, organizer.hashed_password):
        return templates.TemplateResponse(
            "profile.html",
            {"request": request, "organizer": organizer,
             "pw_error": "Current password is incorrect."},
        )
    if len(new_password) < 6:
        return templates.TemplateResponse(
            "profile.html",
            {"request": request, "organizer": organizer,
             "pw_error": "New password must be at least 6 characters."},
        )
    if new_password != confirm_password:
        return templates.TemplateResponse(
            "profile.html",
            {"request": request, "organizer": organizer,
             "pw_error": "New passwords do not match."},
        )
    organizer.hashed_password = hash_password(new_password)
    db.commit()
    return templates.TemplateResponse(
        "profile.html",
        {"request": request, "organizer": organizer,
         "pw_success": "Password changed successfully."},
    )