import hashlib
import hmac
import json
import time

import requests

from tool_config import require_cloud

ACCESS_ID, ACCESS_SECRET, DEVICE_ID, ENDPOINT = require_cloud()


def get_token():
    t = str(int(time.time() * 1000))
    path = "/v1.0/token?grant_type=1"
    sts = ACCESS_ID + t + "GET\n" + hashlib.sha256(b"").hexdigest() + "\n\n" + path
    sign = (
        hmac.new(ACCESS_SECRET.encode(), sts.encode(), hashlib.sha256)
        .hexdigest()
        .upper()
    )
    return requests.get(
        ENDPOINT + path,
        headers={
            "client_id": ACCESS_ID,
            "sign": sign,
            "t": t,
            "sign_method": "HMAC-SHA256",
        },
    ).json()["result"]["access_token"]


def signed_post(path, body, token):
    t = str(int(time.time() * 1000))
    body_str = json.dumps(body, separators=(",", ":"))
    body_hash = hashlib.sha256(body_str.encode()).hexdigest()
    sts = f"{ACCESS_ID}{token}{t}POST\n{body_hash}\n\n{path}"
    sign = (
        hmac.new(ACCESS_SECRET.encode(), sts.encode(), hashlib.sha256)
        .hexdigest()
        .upper()
    )
    return requests.post(
        ENDPOINT + path,
        headers={
            "client_id": ACCESS_ID,
            "access_token": token,
            "sign": sign,
            "t": t,
            "sign_method": "HMAC-SHA256",
            "Content-Type": "application/json",
        },
        data=body_str,
    ).json()


token = get_token()
print(f"Token: {token[:20]}...")

# Test seek - fa suonare il robot
res = signed_post(
    f"/v1.0/devices/{DEVICE_ID}/commands",
    {"commands": [{"code": "seek", "value": True}]},
    token,
)
print(f"Risultato: {res}")
