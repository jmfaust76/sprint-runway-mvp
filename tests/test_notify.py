"""Owner email alerts: off without a password, right recipient and content, never break the app."""

from __future__ import annotations

import smtplib

import notify
import portal as pt


class FakeSMTP:
    sent: list = []
    fail = False

    def __init__(self, host, port, context=None, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def login(self, user, password):
        if FakeSMTP.fail:
            raise smtplib.SMTPAuthenticationError(535, b"bad password")
        self.user, self.password = user, password

    def send_message(self, msg):
        FakeSMTP.sent.append((self.host, self.port, self.user, self.password, msg))


def _on(monkeypatch, password="abcd efgh ijkl mnop"):
    FakeSMTP.sent, FakeSMTP.fail = [], False
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setenv("SPRINTRUNWAY_ADMINS", "owner@example.com")
    monkeypatch.setenv("SPRINTRUNWAY_SMTP_PASSWORD", password)
    for k in ("SPRINTRUNWAY_ALERT_EMAIL", "SPRINTRUNWAY_SMTP_USER", "SPRINTRUNWAY_SMTP_HOST", "SPRINTRUNWAY_SMTP_PORT"):
        monkeypatch.delenv(k, raising=False)


def test_alerts_are_off_without_a_password(monkeypatch):
    monkeypatch.delenv("SPRINTRUNWAY_SMTP_PASSWORD", raising=False)
    assert not notify.enabled() and notify.send("x", "y", background=False) is False


def test_alert_goes_from_and_to_the_owner_via_gmail(monkeypatch):
    _on(monkeypatch)
    assert notify.send("New trial", "hello", background=False)
    host, port, user, password, msg = FakeSMTP.sent[0]
    assert (host, port, user, password) == ("smtp.gmail.com", 465, "owner@example.com", "abcdefghijklmnop")
    assert msg["To"] == msg["From"] == "owner@example.com" and "Manage clients" in msg.get_content()


def test_upload_alert_has_counts_not_contents(monkeypatch):
    _on(monkeypatch)
    sent = []
    monkeypatch.setattr(notify, "send", lambda subject, body, background=True: sent.append((subject, body)) or True)
    c = pt.Client("trial-1", "jo@newco.com", ["jo@newco.com"], trial=True, trial_uploads_used=1)
    up = pt.Upload("u1", "data.xlsx", "jo@newco.com", "2026-12-03T00:00:00+00:00", "/x", products=3, at_risk=2,
                   summary_status="written")
    notify.upload_done(c, up)
    subject, body = sent[0]
    assert "(trial)" in subject and "2 of 3 at risk" in subject and "Trial uploads left: 2 of 3" in body


def test_a_failed_alert_never_raises(monkeypatch, capsys):
    _on(monkeypatch)
    FakeSMTP.fail = True
    assert notify.send("x", "y", background=False)
    assert "alert email failed" in capsys.readouterr().err
