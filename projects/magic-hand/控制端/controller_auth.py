import hashlib
import hmac
import os
from pathlib import Path
import secrets


def controller_key():
    directory = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "RokidDexH13"
    directory.mkdir(exist_ok=True)
    path = directory / "controller.key"
    if not path.exists():
        key = secrets.token_urlsafe(32)
        try:
            with path.open("x") as out:
                out.write(key)
        except FileExistsError:
            pass
    key = path.read_text().strip()
    if len(key) < 32:
        raise ValueError("本机控制密钥无效")
    return key


def signature(key, nonce):
    return hmac.new(key, ("dexh13/device/" + nonce).encode(), hashlib.sha256).hexdigest()


def route_proof(key, challenge):
    """Confirm a route leads to this controller without sending device credentials."""
    return hmac.new(key, b"dexh13/route-check/v1/" + challenge.encode("ascii"), hashlib.sha256).hexdigest()


def issue_device_token(key):
    nonce = secrets.token_urlsafe(32)
    return "d." + nonce + "." + signature(key, nonce)


def valid_device_token(key, token):
    parts = token.split(".")
    return (len(parts) == 3 and parts[0] == "d" and len(parts[1]) == 43
            and hmac.compare_digest(parts[2].encode(), signature(key, parts[1]).encode()))
