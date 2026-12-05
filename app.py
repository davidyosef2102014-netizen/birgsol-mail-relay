"""
BIRGSOL Mail Relay — a tiny service that sends email through a Gmail account
(via an App Password) over SMTP. Used by the BIRGSOL Worker to send OTP codes
and notifications RELIABLY, without the free-tier suspensions of Mailjet/Brevo.

Security: every request MUST carry the header `X-Relay-Secret` matching the
RELAY_SECRET env var — so only our own Worker can send mail through your Gmail.

Env vars (set on Render):
  GMAIL_USER          -> your full Gmail address (e.g. you@gmail.com)
  GMAIL_APP_PASSWORD  -> a 16-char Google "App Password" (NOT your login password)
  RELAY_SECRET        -> a long random string you invent (same value in the Worker)
  MAIL_FROM_NAME      -> optional, the sender display name (default: BIRGSOL AI)

Endpoints (JSON):
  GET  /       -> health {ok, configured}
  POST /send   -> {to, subject, html, toName?}  (header X-Relay-Secret)  -> {ok, sent}
"""
import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formataddr
from typing import Optional

from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="BIRGSOL Mail Relay")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

GMAIL_USER = os.environ.get("GMAIL_USER", "").strip()
GMAIL_APP_PASSWORD = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
RELAY_SECRET = os.environ.get("RELAY_SECRET", "")
FROM_NAME = os.environ.get("MAIL_FROM_NAME", "BIRGSOL AI")


def _emailok(e: str) -> bool:
    e = str(e or "")
    return "@" in e and "." in e.split("@")[-1] and " " not in e


class SendReq(BaseModel):
    to: str
    subject: str
    html: str
    toName: Optional[str] = ""


@app.get("/")
def health():
    return {
        "ok": True,
        "service": "birgsol-mail-relay",
        "configured": bool(GMAIL_USER and GMAIL_APP_PASSWORD and RELAY_SECRET),
    }


@app.post("/send")
def send(r: SendReq, x_relay_secret: str = Header(default="")):
    # 🔒 only our Worker (which knows RELAY_SECRET) may send mail through this Gmail
    if not RELAY_SECRET or x_relay_secret != RELAY_SECRET:
        raise HTTPException(401, "unauthorized")
    if not (GMAIL_USER and GMAIL_APP_PASSWORD):
        raise HTTPException(500, "mail not configured (GMAIL_USER / GMAIL_APP_PASSWORD missing)")
    if not _emailok(r.to):
        raise HTTPException(400, "bad recipient")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = (r.subject or "BIRGSOL AI")[:300]
    msg["From"] = formataddr((FROM_NAME, GMAIL_USER))
    msg["To"] = formataddr((r.toName or "", r.to)) if r.toName else r.to
    msg.attach(MIMEText(r.html or "", "html", "utf-8"))

    try:
        with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=20) as s:
            s.login(GMAIL_USER, GMAIL_APP_PASSWORD)
            s.sendmail(GMAIL_USER, [r.to], msg.as_string())
        return {"ok": True, "sent": True}
    except smtplib.SMTPAuthenticationError:
        raise HTTPException(502, "gmail auth failed — check GMAIL_USER and the 16-char App Password")
    except Exception as e:
        raise HTTPException(502, "send failed: " + str(e)[:200])
