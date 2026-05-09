#!/usr/bin/env python3
"""
test_select_room.py
====================
Testa il comando "pulisci stanza specifica" via Tuya Cloud API.

Eseguire a casa con il robot al dock e raggiungibile.

Uso:
  python3 test_select_room.py <room_id> [clean_times]

  room_id:     0=Stanza1, 1=Stanza2, ..., 5=Stanza6
  clean_times: 1 (default) oppure 2

Esempi:
  python3 test_select_room.py 3      # Stanza4, 1 passaggio
  python3 test_select_room.py 0 2    # Stanza1, 2 passaggi

Prerequisiti:
  pip install requests tinytuya
  Crea un file .env nella root del progetto usando .env.example come base.
"""

import sys, time, base64, hmac, hashlib, requests, json

from tool_config import require_cloud, require_local_device

ACCESS_ID, ACCESS_SECRET, DEVICE_ID, ENDPOINT = require_cloud()
DEVICE_ID, IP, LOCAL_KEY = require_local_device()

ROOM_NAMES = {0:"Stanza1", 1:"Stanza2", 2:"Stanza3",
              3:"Stanza4", 4:"Stanza5", 5:"Stanza6"}


def get_token():
    t = str(int(time.time() * 1000))
    path = "/v1.0/token?grant_type=1"
    sts = ACCESS_ID + t + "GET\n" + hashlib.sha256(b"").hexdigest() + "\n\n" + path
    sign = hmac.new(ACCESS_SECRET.encode(), sts.encode(), hashlib.sha256).hexdigest().upper()
    r = requests.get(ENDPOINT + path, headers={
        "client_id": ACCESS_ID, "sign": sign, "t": t, "sign_method": "HMAC-SHA256"
    }, timeout=10)
    return r.json()["result"]["access_token"]


def signed_post(path, body, token):
    t = str(int(time.time() * 1000))
    body_str = json.dumps(body, separators=(",", ":"))
    body_hash = hashlib.sha256(body_str.encode()).hexdigest()
    sts = f"{ACCESS_ID}{token}{t}POST\n{body_hash}\n\n{path}"
    sign = hmac.new(ACCESS_SECRET.encode(), sts.encode(), hashlib.sha256).hexdigest().upper()
    r = requests.post(ENDPOINT + path, headers={
        "client_id": ACCESS_ID, "access_token": token,
        "sign": sign, "t": t, "sign_method": "HMAC-SHA256",
        "Content-Type": "application/json"
    }, data=body_str, timeout=10)
    return r.json()


def build_payload_v1(room_id: int, clean_times: int = 1) -> bytes:
    """
    Ipotesi V1: stessa struttura del broadcast 0x530101 del robot,
    con flag=0xFF per indicare "seleziona questa stanza".
    
    Struttura body 12b:
      [0]  room_id
      [1]  0x01 costante
      [2]  0x00
      [3]  0x01 costante
      [4-5] 0x00
      [6]  tipo pulizia (0x02=sweep+mop)
      [7-9] 0x00
      [10] 0xFF = flag attivo
      [11] clean_times (1 o 2)
    """
    body = bytes([room_id, 0x01, 0x00, 0x01, 0x00, 0x00,
                  0x02, 0x00, 0x00, 0x00, 0xFF, clean_times])
    header = bytes([0xAA, 0x00, len(body), 0x53, 0x01, 0x01])
    raw = header + body
    checksum = 0
    for b in raw:
        checksum ^= b
    return raw + bytes([checksum])


def build_payload_v2(room_id: int, clean_times: int = 1) -> bytes:
    """
    Ipotesi V2: opcode 0x53 0x01 0x02 (subtype diverso da 0x01).
    La lista stanze statiche usa 0x53 0x01 0x06 (6 stanze).
    Il broadcast di stanza corrente usa 0x53 0x01 0x01 (1 stanza).
    Forse il comando di selezione usa 0x53 0x01 0x02?
    
    Body semplificato: [n_rooms=1] [room_id] [clean_times]
    """
    body = bytes([0x01, room_id, clean_times])
    header = bytes([0xAA, 0x00, len(body), 0x53, 0x01, 0x02])
    raw = header + body
    checksum = 0
    for b in raw:
        checksum ^= b
    return raw + bytes([checksum])


def build_payload_v3(room_id: int, clean_times: int = 1) -> bytes:
    """
    Ipotesi V3: opcode completamente diverso per il comando di selezione.
    Alcuni firmware Tuya usano 0x42 ('B') per i comandi bidirenzionali.
    
    Body: [room_id] [clean_times]
    """
    body = bytes([room_id, clean_times])
    header = bytes([0xAA, 0x00, len(body), 0x42, 0x01, 0x01])
    raw = header + body
    checksum = 0
    for b in raw:
        checksum ^= b
    return raw + bytes([checksum])


def listen_for_response(seconds=10):
    """Ascolta DP 15 in locale per vedere se il robot risponde."""
    try:
        import tinytuya
        d = tinytuya.OutletDevice(DEVICE_ID, IP, LOCAL_KEY)
        d.set_version(3.3)
        d.set_socketPersistent(True)
        d.set_socketTimeout(3)
        d.status()
        
        print(f"  Ascolto risposta per {seconds}s...")
        end = time.time() + seconds
        responses = []
        while time.time() < end:
            try:
                data = d.receive()
                if data and isinstance(data, dict) and "dps" in data:
                    for key in ["4", "5", "15"]:
                        if key in data["dps"]:
                            val = data["dps"][key]
                            ts = time.strftime("%H:%M:%S")
                            if key == "15" and val:
                                raw = base64.b64decode(val)
                                opcode = f"0x{raw[3]:02x}{raw[4]:02x}{raw[5]:02x}" if len(raw) >= 6 else "?"
                                flag = raw[16] if len(raw) > 16 else "?"
                                print(f"    [{ts}] DP15 [{len(raw)}b op={opcode} flag={flag}]: {val[:40]}")
                                responses.append(("dp15", val, raw))
                            else:
                                print(f"    [{ts}] DP{key} = {val}")
                                responses.append((f"dp{key}", val, None))
            except Exception:
                pass
        d.close()
        return responses
    except ImportError:
        print("  (tinytuya non disponibile, skip ascolto locale)")
        return []


def test_payload(token, version_name, payload, room_id, listen=True):
    """Invia un payload via cloud e osserva la risposta."""
    b64 = base64.b64encode(payload).decode()
    print(f"\n  [{version_name}] room_id={room_id}, payload={payload.hex()}")
    print(f"  base64: {b64}")

    # Step 1: command_trans con il payload
    res = signed_post(
        f"/v1.0/devices/{DEVICE_ID}/commands",
        {"commands": [{"code": "command_trans", "value": b64}]},
        token
    )
    ok = res.get("success", False)
    print(f"  command_trans → success={ok} {'' if ok else res.get('msg','')}")

    if listen and ok:
        responses = listen_for_response(8)
        # Controlla se il robot ha risposto con flag=0xFF (stanza selezionata)
        for kind, val, raw in responses:
            if kind == "dp15" and raw and len(raw) > 16 and raw[16] == 0xFF:
                print(f"  ✅ ROBOT RISPONDE CON FLAG=0xFF — payload accettato!")
                return True
            if kind == "dp4" and val == "select_room":
                print(f"  ✅ DP4 = select_room — selezione ricevuta!")

    return ok


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)

    room_id = int(sys.argv[1])
    clean_times = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    room_name = ROOM_NAMES.get(room_id, f"Stanza{room_id+1}")

    print(f"\n{'='*70}")
    print(f"TEST SELECT_ROOM: {room_name} (id={room_id}), {clean_times} passaggio/i")
    print(f"{'='*70}")

    token = get_token()
    print(f"Token: {token[:20]}...")

    # ── Step 1: mode = select_room ────────────────────────────────────────────
    print(f"\n1. Imposto mode=select_room...")
    res = signed_post(
        f"/v1.0/devices/{DEVICE_ID}/commands",
        {"commands": [{"code": "mode", "value": "select_room"}]},
        token
    )
    print(f"   → {res.get('success')} {res.get('msg','')}")
    time.sleep(1)

    # ── Step 2: testa i payload in sequenza ───────────────────────────────────
    print(f"\n2. Invio payload command_trans (3 varianti)...")

    variants = [
        ("V1 - opcode 0x530101 flag=0xFF", build_payload_v1(room_id, clean_times)),
        ("V2 - opcode 0x530102 n+id+times", build_payload_v2(room_id, clean_times)),
        ("V3 - opcode 0x420101",            build_payload_v3(room_id, clean_times)),
    ]

    accepted = None
    for name, payload in variants:
        success = test_payload(token, name, payload, room_id, listen=True)
        if success:
            accepted = (name, payload)
            # Se il robot risponde positivamente, fermati qui
            break
        time.sleep(2)

    # ── Step 3: switch_go = True ──────────────────────────────────────────────
    print(f"\n3. Avvio pulizia con switch_go=True...")
    res = signed_post(
        f"/v1.0/devices/{DEVICE_ID}/commands",
        {"commands": [{"code": "switch_go", "value": True}]},
        token
    )
    print(f"   → {res.get('success')} {res.get('msg','')}")

    print(f"\n{'='*70}")
    print("OSSERVA IL ROBOT:")
    print(f"  - Si dirige verso {room_name}? → payload V1 funziona")
    print(f"  - Va in una stanza a caso?     → payload non recepito ma avvia comunque")
    print(f"  - Non si muove?                → errore nel comando")
    print()
    print("Dopo aver osservato, premi Ctrl+C o aspetta 60s per fermare il monitoring.")
    print(f"{'='*70}\n")

    # Monitoring finale
    responses = listen_for_response(60)

    print("\n📋 RISULTATO DA RIPORTARE:")
    print(f"  room_id testato: {room_id} ({room_name})")
    if accepted:
        print(f"  Payload accettato: {accepted[0]}")
        print(f"  base64: {base64.b64encode(accepted[1]).decode()}")
    print(f"  Il robot è andato nella stanza giusta? [SI/NO/ALTRA]")
    print(f"  Se SI → aggiornare clean_rooms() in map/cloud.py")


if __name__ == "__main__":
    main()
