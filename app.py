"""
BIRGSOL Mail Relay — sends email through the Gmail **API over HTTPS** (not SMTP,
which Render blocks). Uses an OAuth2 refresh token for the sender's Gmail account.
Reliable, free, no domain needed, and never suspended like Mailjet/Brevo.

Security: every /send request MUST carry header `X-Relay-Secret` == RELAY_SECRET.

Env vars (set on Render):
  GMAIL_USER            -> the sender Gmail address (e.g. you@gmail.com)
  RELAY_SECRET          -> long random string (same value in the Worker)
  GOOGLE_CLIENT_ID      -> OAuth client id
  GOOGLE_CLIENT_SECRET  -> OAuth client secret
  GOOGLE_REFRESH_TOKEN  -> refresh token with scope gmail.send (from OAuth Playground)
  MAIL_FROM_NAME        -> optional sender display name (default: BIRGSOL AI)

Endpoints:
  GET  /       -> {ok, configured}
  POST /send   -> {to, subject, html, toName?}  (header X-Relay-Secret)  -> {ok, sent}
"""
import os
import json
import base64
import urllib.request
import urllib.parse
import urllib.error
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formataddr
from typing import Optional

from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

app = FastAPI(title="BIRGSOL Mail Relay (Gmail API)")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"]
)

GMAIL_USER = os.environ.get("GMAIL_USER", "").strip()
RELAY_SECRET = os.environ.get("RELAY_SECRET", "")
FROM_NAME = os.environ.get("MAIL_FROM_NAME", "BIRGSOL AI")
CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
REFRESH_TOKEN = os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()


def _emailok(e: str) -> bool:
    e = str(e or "")
    return "@" in e and "." in e.split("@")[-1] and " " not in e


def _access_token() -> str:
    data = urllib.parse.urlencode({
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": REFRESH_TOKEN,
        "grant_type": "refresh_token",
    }).encode()
    req = urllib.request.Request(
        "https://oauth2.googleapis.com/token", data=data, method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode())["access_token"]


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
        "mode": "gmail-api",
        "configured": bool(GMAIL_USER and RELAY_SECRET and CLIENT_ID and CLIENT_SECRET and REFRESH_TOKEN),
    }


@app.post("/send")
def send(r: SendReq, x_relay_secret: str = Header(default="")):
    if not RELAY_SECRET or x_relay_secret != RELAY_SECRET:
        raise HTTPException(401, "unauthorized")
    if not (GMAIL_USER and CLIENT_ID and CLIENT_SECRET and REFRESH_TOKEN):
        raise HTTPException(500, "mail not configured (missing GMAIL_USER / GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET / GOOGLE_REFRESH_TOKEN)")
    if not _emailok(r.to):
        raise HTTPException(400, "bad recipient")

    msg = MIMEMultipart("alternative")
    msg["Subject"] = (r.subject or "BIRGSOL AI")[:300]
    msg["From"] = formataddr((FROM_NAME, GMAIL_USER))
    msg["To"] = formataddr((r.toName or "", r.to)) if r.toName else r.to
    msg.attach(MIMEText(r.html or "", "html", "utf-8"))
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()

    try:
        token = _access_token()
    except urllib.error.HTTPError as e:
        raise HTTPException(502, "oauth token failed: " + e.read().decode()[:200])
    except Exception as e:
        raise HTTPException(502, "oauth token error: " + str(e)[:200])

    try:
        body = json.dumps({"raw": raw}).encode()
        req = urllib.request.Request(
            "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
            data=body, method="POST",
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            out = json.loads(resp.read().decode())
        return {"ok": True, "sent": True, "id": out.get("id")}
    except urllib.error.HTTPError as e:
        raise HTTPException(502, "gmail send failed: " + e.read().decode()[:250])
    except Exception as e:
        raise HTTPException(502, "gmail send error: " + str(e)[:200])
