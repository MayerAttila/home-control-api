"""Render the prebuilt React Email template and send via Resend from the Jetson."""
from html import escape
from urllib.parse import urlencode
import json
import logging
import os
from pathlib import Path
import secrets

import httpx

log = logging.getLogger("home_control.mail")


def send(account, code):
    template = json.loads(Path(__file__).with_name("recovery.json").read_text(encoding="utf-8"))
    link = "http://127.0.0.1:15371/reset#" + urlencode({"name":account.username, "code":code})
    placeholder = "https://example.invalid/HC_RESET_LINK"
    html = template["html"].replace(placeholder, escape(link)).replace("HC_USER_PLACEHOLDER", escape(account.username))
    text = template["text"].replace(placeholder, link).replace("HC_USER_PLACEHOLDER", account.username)
    response = httpx.post("https://api.resend.com/emails", timeout=10, trust_env=False,
        headers={"Authorization": "Bearer " + os.environ["RESEND_API_KEY"],
                 "Idempotency-Key": secrets.token_hex(24)},
        json={"from": "Home Control <" + os.environ["HC_EMAIL_FROM"] + ">",
              "to": [account.email], "subject": "Home Control · Jelszó helyreállítása",
              "html": html, "text": text})
    if response.status_code != 200 or not response.json().get("id"):
        log.warning("Resend rejected delivery, HTTP %s", response.status_code)
        return False
    return True


def deliver(name):
    from django.contrib.auth.models import User
    from django.contrib.auth.tokens import default_token_generator
    from django.core.cache import cache
    try:
        account = User.objects.filter(username__iexact=name, is_active=True).first()
        if not account or not account.email or not account.has_usable_password():
            return
        if not cache.add("hc-mail-user-" + str(account.pk), True, timeout=60):
            return
        send(account, default_token_generator.make_token(account))
    except Exception:
        log.warning("Password reset email failed")


def enqueue(body, background, accounts):
    from django.core.cache import cache
    if not os.getenv("RESEND_API_KEY") or not os.getenv("HC_EMAIL_FROM"):
        return {"error": "A levélküldés nincs beállítva. Kérj kódot az admintól."}
    name = str(body.get("name", "")).strip()
    if not 3 <= len(name) <= 48:
        return {"error": "Add meg a felhasználónevedet."}
    # Single API worker. Bound the total requests as well as sends per account.
    cache.add("hc-recovery-burst", 0, timeout=60)
    if cache.incr("hc-recovery-burst") <= 12:
        background.add_task(accounts.execute, deliver, name)
    return {"ok": True}
