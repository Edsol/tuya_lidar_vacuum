# Salva come explore_api.py e lancia con:
# python3 explore_api.py

import hashlib
import hmac
import json
import time

import requests

from tool_config import require_cloud, require_uid

ACCESS_ID, ACCESS_SECRET, DEVICE_ID, ENDPOINT = require_cloud()
UID = require_uid()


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


def signed_get(path, token):
    if "?" in path:
        bp, q = path.split("?", 1)
        params = dict(p.split("=", 1) for p in q.split("&") if "=" in p)
        fp = bp + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    else:
        fp = path
    t = str(int(time.time() * 1000))
    sts = f"{ACCESS_ID}{token}{t}GET\n{hashlib.sha256(b'').hexdigest()}\n\n{fp}"
    sign = (
        hmac.new(ACCESS_SECRET.encode(), sts.encode(), hashlib.sha256)
        .hexdigest()
        .upper()
    )
    return requests.get(
        ENDPOINT + fp,
        headers={
            "client_id": ACCESS_ID,
            "access_token": token,
            "sign": sign,
            "t": t,
            "sign_method": "HMAC-SHA256",
        },
    ).json()


token = get_token()
print(f"Token OK\n")

tests = [
    ("1. Device Info", f"/v1.0/devices/{DEVICE_ID}"),
    ("2. Device Status", f"/v1.0/devices/{DEVICE_ID}/status"),
    ("3. Device Functions", f"/v1.0/devices/{DEVICE_ID}/functions"),
    ("4. Device Properties", f"/v1.0/devices/{DEVICE_ID}/properties"),
    ("5. Device Logs", f"/v1.0/devices/{DEVICE_ID}/logs?type=1"),
    ("6. Device Timers", f"/v1.0/devices/{DEVICE_ID}/timers"),
    ("7. Map Rooms", f"/v1.0/users/{UID}/devices/{DEVICE_ID}/map/rooms"),
    ("8. Map List", f"/v1.0/users/{UID}/devices/{DEVICE_ID}/map/list"),
    ("9. No-go Zones", f"/v1.0/users/{UID}/devices/{DEVICE_ID}/map/no-go-zones"),
    (
        "10. History Map",
        f"/v1.0/users/{UID}/devices/{DEVICE_ID}/sweeper/history-map?page=1&page_size=5",
    ),
    ("11. Clean Record", f"/v1.0/users/{UID}/devices/{DEVICE_ID}/sweeper/clean-record"),
    ("12. Sweep Count", f"/v1.0/users/{UID}/devices/{DEVICE_ID}/sweeper/sweep-count"),
    ("13. Consumables", f"/v1.0/devices/{DEVICE_ID}/sweeper/consumables"),
    ("14. Statistics", f"/v1.0/devices/{DEVICE_ID}/sweeper/statistics"),
    ("15. Notifications", f"/v1.0/devices/{DEVICE_ID}/notifications"),
    ("16. Map multi-floor", f"/v1.0/users/{UID}/devices/{DEVICE_ID}/sweeper/multi-map"),
]

for name, path in tests:
    res = signed_get(path, token)
    ok = res.get("success", False)
    code = res.get("code", "-")
    if ok:
        result = json.dumps(res.get("result", {}), ensure_ascii=False)
        print(f"✅ {name}")
        print(f"   {result[:300]}")
    else:
        print(f"❌ {name}: code={code} msg={res.get('msg', '?')}")
    print()
    time.sleep(0.2)
