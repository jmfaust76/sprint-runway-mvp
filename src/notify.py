"""Email alerts to the SprintRunway owner: a new trial started, or someone uploaded a spreadsheet.

Sent through Gmail (or any SMTP server) with an app password, from the owner's account to the owner.
Configured by environment variables / Streamlit secrets; with no password set, alerts are simply off.

    SPRINTRUNWAY_SMTP_PASSWORD   the Gmail app password (required to turn alerts on)
    SPRINTRUNWAY_ALERT_EMAIL     who gets alerts       (default: the first SPRINTRUNWAY_ADMINS email)
    SPRINTRUNWAY_SMTP_USER       account that sends    (default: the alert email)
    SPRINTRUNWAY_SMTP_HOST/PORT  default smtp.gmail.com / 465
    SPRINTRUNWAY_PUBLIC_URL      link in the email     (default: the hosted site)

Alerts carry only what you need to follow up: the person's email, company, how many products and how many
at risk. Never spreadsheet contents or people's names. A failed alert never breaks the app.
"""

from __future__ import annotations

import os
import smtplib
import ssl
import sys
import threading
from email.message import EmailMessage

import portal as pt

DEFAULT_URL = "https://sprintrunway-demo.streamlit.app"


def _settings() -> dict | None:
    password = os.environ.get("SPRINTRUNWAY_SMTP_PASSWORD", "").replace(" ", "").strip()
    admins = sorted(pt.admin_emails())
    to = pt.normalize_email(os.environ.get("SPRINTRUNWAY_ALERT_EMAIL", "")) or (admins[0] if admins else "")
    if not password or not to:
        return None
    return {"to": to, "user": os.environ.get("SPRINTRUNWAY_SMTP_USER", "").strip() or to, "password": password,
            "host": os.environ.get("SPRINTRUNWAY_SMTP_HOST", "smtp.gmail.com"),
            "port": int(os.environ.get("SPRINTRUNWAY_SMTP_PORT", "465"))}


def enabled() -> bool:
    return _settings() is not None


def _send(cfg: dict, subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, cfg["user"], cfg["to"]
    msg.set_content(body)
    try:
        with smtplib.SMTP_SSL(cfg["host"], cfg["port"], context=ssl.create_default_context(), timeout=20) as s:
            s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
    except (OSError, smtplib.SMTPException) as exc:     # never surface to the visitor
        print(f"[sprintrunway] alert email failed: {type(exc).__name__}: {exc}", file=sys.stderr)


def send(subject: str, body: str, background: bool = True) -> bool:
    """Queue an alert. Returns False when alerts are off. Runs in a background thread so pages don't wait."""
    cfg = _settings()
    if cfg is None:
        return False
    body += f"\n\nOpen SprintRunway (Manage clients): {os.environ.get('SPRINTRUNWAY_PUBLIC_URL', DEFAULT_URL)}\n"
    if background:
        threading.Thread(target=_send, args=(cfg, subject, body), daemon=True).start()
    else:
        _send(cfg, subject, body)
    return True


# -- the alerts themselves (wording lives here so it's easy to change)
def trial_started(email: str) -> bool:
    return send(f"New SprintRunway trial: {email}",
                f"{email} just signed in and started a free trial "
                f"({pt.TRIAL_MAX_UPLOADS} uploads). Nothing uploaded yet.")


def upload_done(client: pt.Client, up: pt.Upload) -> bool:
    who = f"{client.name} (trial)" if client.trial else client.name
    left = pt.trial_uploads_left(client)
    tag = " [example data]" if up.is_example else ""
    lines = [f"{up.uploaded_by} uploaded {up.filename} for {who}{tag}.",
             f"Products: {up.products}, at risk: {up.at_risk}.",
             f"Claude summary: {up.summary_status or 'n/a'}."]
    if left is not None:
        lines.append(f"Trial uploads left: {left} of {pt.TRIAL_MAX_UPLOADS}.")
    return send(f"SprintRunway upload: {who}{tag} ({up.at_risk} of {up.products} at risk)", "\n".join(lines))


def upload_failed(client: pt.Client, uploaded_by: str, filename: str, reason: str) -> bool:
    who = f"{client.name} (trial)" if client.trial else client.name
    return send(f"SprintRunway upload failed: {who}",
                f"{uploaded_by} tried to upload {filename} for {who}, but it couldn't be used:\n\n{reason}\n\n"
                "Worth a quick reply offering help with the template.")
