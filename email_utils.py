import smtplib
import os
import base64
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.mime.image import MIMEImage
from dotenv import load_dotenv

load_dotenv()

SMTP_EMAIL = os.getenv("SMTP_EMAIL")
SMTP_APP_PASSWORD = os.getenv("SMTP_APP_PASSWORD")
SMTP_SERVER = "smtp.gmail.com"
SMTP_PORT = 587


def send_email(to_email: str, subject: str, html_body: str,
                embedded_image_base64: str = None, image_cid: str = None) -> bool:
    """Sends an HTML email via Gmail SMTP. Optionally embeds one inline image
    (e.g. a QR code) referenced in html_body as cid:<image_cid>."""
    msg = MIMEMultipart("related")
    msg["Subject"] = subject
    msg["From"] = SMTP_EMAIL
    msg["To"] = to_email

    alt = MIMEMultipart("alternative")
    footer = """
    <div style="margin-top:32px;padding-top:20px;border-top:1px solid #e5e5e5;text-align:center">
      <p style="color:#4B3FA6;font-weight:800;font-size:14px;margin:0 0 4px">EventFlow</p>
      <p style="color:#999;font-size:11px;margin:0 0 8px">The smartest way to run your events.</p>
      <p style="color:#aaa;font-size:11px;margin:0">This is an automated message — please do not reply to this email.</p>
    </div>
    """
    alt.attach(MIMEText(html_body + footer, "html"))
    msg.attach(alt)

    if embedded_image_base64 and image_cid:
        img_data = base64.b64decode(embedded_image_base64)
        image = MIMEImage(img_data)
        image.add_header("Content-ID", f"<{image_cid}>")
        image.add_header("Content-Disposition", "inline", filename="qrcode.png")
        msg.attach(image)

    try:
        with smtplib.SMTP(SMTP_SERVER, SMTP_PORT) as server:
            server.starttls()
            server.login(SMTP_EMAIL, SMTP_APP_PASSWORD)
            server.sendmail(SMTP_EMAIL, to_email, msg.as_string())
        return True
    except Exception as e:
        print(f"Email send failed: {e}")
        return False