import hashlib
import hmac
import json
import os
import time
from urllib.parse import parse_qsl
from fastapi import Header, HTTPException

def verify_telegram_init_data(init_data: str, max_age_seconds: int = 86400) -> dict:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    if not token:
        raise HTTPException(503, "Telegram authentication is not configured")
    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
        received_hash = pairs.pop("hash")
        auth_date = int(pairs["auth_date"])
        user = json.loads(pairs["user"])
    except Exception:
        raise HTTPException(401, "Invalid Telegram initData")
    if abs(time.time() - auth_date) > max_age_seconds:
        raise HTTPException(401, "Telegram session expired")
    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", token.encode("utf-8"), hashlib.sha256).digest()
    calculated_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calculated_hash, received_hash):
        raise HTTPException(401, "Telegram signature verification failed")
    if not isinstance(user, dict) or not user.get("id"):
        raise HTTPException(401, "Telegram user is missing")
    return user

async def current_user(x_telegram_init_data: str | None = Header(default=None)) -> dict:
    if x_telegram_init_data:
        return verify_telegram_init_data(x_telegram_init_data)
    # Explicit opt-in local development only. Never enable on a public server.
    if os.getenv("ALLOW_DEV_AUTH", "false").lower() == "true":
        return {"id": 100000001, "first_name": "Local", "username": "local_demo"}
    raise HTTPException(401, "Open FRAMEFLOW inside Telegram to sign in")
