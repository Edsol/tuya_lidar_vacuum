#!/usr/bin/env python3
"""
test_dp_dustin.py
==================
Raccolta di tutti i test DP pianificati per il Dustin 7100.
Eseguire a casa con il robot raggiungibile su LAN.

Configurazione: crea un file .env nella root del progetto usando .env.example.
"""

import tinytuya
import time
import base64
import struct
import hmac, hashlib, requests, json

from tool_config import (
    PROTO,
    require_cloud,
    require_local_device,
)

ACCESS_ID, ACCESS_SECRET, DEVICE_ID, ENDPOINT = require_cloud()
DEVICE_ID, IP, LOCAL_KEY = require_local_device()


# ─────────────────────────────────────────────────────────────────────────────
# HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def make_device():
    d = tinytuya.OutletDevice(DEVICE_ID, IP, LOCAL_KEY)
    d.set_version(PROTO)
    d.set_socketPersistent(True)
    d.set_socketTimeout(5)
    return d

def listen(d, seconds, label=""):
    """Ascolta frame DP 14/15 per N secondi. Ritorna lista di payload."""
    end = time.time() + seconds
    frames = []
    while time.time() < end:
        try:
            data = d.receive()
            if data and isinstance(data, dict) and "dps" in data:
                for key in ["14", "15"]:
                    if key in data["dps"]:
                        payload = data["dps"][key]
                        raw = base64.b64decode(payload) if payload else b""
                        opcode = f"0x{raw[3]:02x}{raw[4]:02x}{raw[5]:02x}" if len(raw) >= 6 else "?"
                        print(f"  DP{key} [{len(raw)}b op={opcode}]: {payload[:60]}")
                        frames.append((key, payload, raw))
        except Exception:
            pass
    return frames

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


# ─────────────────────────────────────────────────────────────────────────────
# TEST A — Sniff passivo durante pulizia attiva  (⭐ PRIORITÀ ALTA)
#
# STATO: DA FARE
#
# Obiettivo: vedere se durante una pulizia vera arrivano payload nuovi su DP 14
# (path_data) o nuovi opcode su DP 15 che non abbiamo ancora visto.
#
# Come eseguire:
#   1. Avvia il robot in pulizia (dall'app o dal robot stesso)
#   2. Mentre pulisce, esegui: python3 test_dp_dustin.py sniff
#   3. Lascia girare 3-5 minuti
#
# Payload noti (da ignorare, già analizzati):
#   0x4D013B  = ACK / keepalive
#   0x530106  = lista 6 stanze (configurazione statica)
#   0x530101  = stanza corrente in pulizia (cambia con room_id al byte 6)
#   0x390103  = 3 zone rettangolari (no-go / no-mop)
#   0x130013  = heartbeat corto
#   0x550100  = trigger
#   0x57      = trigger corto
#
# Cosa cercare:
#   - DP 14 popolato (path/traiettoria) → JACKPOT
#   - DP 15 con opcode diversi da quelli sopra → nuova info
#   - Payload DP 15 con lunghezza > 100 byte → potrebbe essere mappa
# ─────────────────────────────────────────────────────────────────────────────
def test_A_sniff_passivo(durata_sec=180):
    print(f"\n{'='*70}")
    print(f"TEST A — Sniff passivo {durata_sec}s (AVVIA IL ROBOT PRIMA!)")
    print(f"{'='*70}")

    d = make_device()
    d.status()

    KNOWN_OPCODES = {"4d013b", "530106", "530101", "390103", "130013", "550100", "570000"}
    seen = set()
    end = time.time() + durata_sec
    last_trigger = 0

    print("Ascolto in corso… (Ctrl+C per interrompere)\n")
    while time.time() < end:
        # ogni 10s triggeriamo get_both
        if time.time() - last_trigger > 10:
            try:
                d.set_value(16, "get_both", nowait=True)
                last_trigger = time.time()
            except Exception:
                pass

        try:
            data = d.receive()
            if data and isinstance(data, dict) and "dps" in data:
                ts = time.strftime("%H:%M:%S")
                for key in ["14", "15"]:
                    if key in data["dps"]:
                        payload = data["dps"][key]
                        if not payload:
                            continue
                        raw = base64.b64decode(payload)
                        opcode = f"{raw[3]:02x}{raw[4]:02x}{raw[5]:02x}" if len(raw) >= 6 else "000000"
                        is_new = payload not in seen
                        seen.add(payload)
                        marker = " ⭐ NUOVO" if is_new else ""
                        known = "" if opcode not in KNOWN_OPCODES else " (noto)"
                        print(f"[{ts}] DP{key} [{len(raw)}b op=0x{opcode}]{known}{marker}: {payload[:60]}")

                for key in ["5", "4", "28"]:
                    if key in data["dps"]:
                        print(f"[{time.strftime('%H:%M:%S')}] DP{key} = {data['dps'][key]}")
        except Exception:
            pass

    d.close()
    print(f"\nFine sniff. Payload unici visti: {len(seen)}")


# ─────────────────────────────────────────────────────────────────────────────
# TEST B — Cattura payload select_room  (⭐⭐ PRIORITÀ MASSIMA)
#
# STATO: DA FARE — questo è il test più importante rimasto
#
# Obiettivo: catturare il payload esatto che l'app Tuya invia su DP 15
#            quando si seleziona una stanza e si preme "Pulisci".
#            Serve per implementare clean_rooms() nel componente HA.
#
# Come eseguire:
#   1. Lancia questo script: python3 test_dp_dustin.py select_room
#   2. Sul telefono, apri l'app Tuya → seleziona UNA stanza (es. Stanza1) → Pulisci
#   3. Guarda i payload stampati
#   4. Ferma la pulizia dall'app dopo qualche secondo
#
# Cosa cercare:
#   - Un payload DP 15 con opcode 0x53 che NON sia quello statico noto
#   - Oppure un opcode diverso (0x52? 0x54? 0x42?) con la lista room_id
#   - Il payload dovrebbe contenere il room_id della stanza selezionata (0-5)
#
# Una volta catturato, aggiornare TuyaCloudClient.clean_rooms() in:
#   custom_components/tuya_lidar_vacuum/map/cloud.py  riga ~280
# ─────────────────────────────────────────────────────────────────────────────
def test_B_cattura_select_room():
    print(f"\n{'='*70}")
    print("TEST B — Cattura payload select_room")
    print("  Azione richiesta: seleziona UNA stanza nell'app e premi Pulisci")
    print(f"{'='*70}")

    d = make_device()
    d.status()

    # Payload statici noti da ignorare
    STATIC_KNOWN = {
        "qgBLUwEGAAAAAAAAAgAAAAABAQAAAAAAAgAAAAABAgAAAAAAAgAAAAABAwAAAAAAAgAAAAABBAAAAAAAAgAAAAABBQAAAAAAAQEAAAABew==",
        "qgACEwAT",
        "qgADVQEAVg==",
        "qgABV1c=",
        "qgA5OQEDAAT4nggv+d4IL/neBov4ngaLAgT4/QKl+nkCpfp5AdP4/QHTAAT54wTa+zoE2vs6A9/54wPfGg==",
    }

    seen = set()
    print("\nIn ascolto per 120 secondi. Usa l'app Tuya adesso!\n")
    end = time.time() + 120

    while time.time() < end:
        try:
            data = d.receive()
            if data and isinstance(data, dict) and "dps" in data:
                ts = time.strftime("%H:%M:%S")
                for key in ["14", "15"]:
                    if key in data["dps"]:
                        payload = data["dps"][key]
                        if not payload or payload in STATIC_KNOWN:
                            continue
                        if payload not in seen:
                            seen.add(payload)
                            raw = base64.b64decode(payload)
                            opcode = f"0x{raw[3]:02x} 0x{raw[4]:02x} 0x{raw[5]:02x}" if len(raw) >= 6 else "?"
                            print(f"\n[{ts}] ⭐ DP{key} NUOVO [{len(raw)}b] opcode={opcode}")
                            print(f"  base64: {payload}")
                            print(f"  hex:    {raw.hex()}")
                            print(f"  bytes:  {list(raw[:20])}")
                for key in ["4", "5"]:
                    if key in data["dps"]:
                        print(f"[{time.strftime('%H:%M:%S')}] DP{key} = {data['dps'][key]}")
        except Exception:
            pass

    d.close()
    print(f"\nFine. Payload nuovi catturati: {len(seen)}")
    print("Copia i payload sopra e aggiorna clean_rooms() in map/cloud.py")


# ─────────────────────────────────────────────────────────────────────────────
# TEST C — Verifica comando clean_rooms via cloud  (DA FARE DOPO TEST B)
#
# STATO: DA FARE (richiede payload da TEST B)
#
# Obiettivo: testare l'implementazione di clean_rooms() una volta che
#            il payload è stato catturato e implementato.
#
# Modifica prima TuyaCloudClient.clean_rooms() in map/cloud.py,
# poi esegui: python3 test_dp_dustin.py clean_room <room_id>
#
# Esempi:
#   python3 test_dp_dustin.py clean_room 0   # Stanza1
#   python3 test_dp_dustin.py clean_room 3   # Stanza4
# ─────────────────────────────────────────────────────────────────────────────
def test_C_cloud_clean_room(room_id: int):
    print(f"\n{'='*70}")
    print(f"TEST C — Cloud clean_room (room_id={room_id})")
    print(f"{'='*70}")

    token = get_token()
    print(f"Token: {token[:20]}...")

    # Step 1: mode = select_room
    res = signed_post(f"/v1.0/devices/{DEVICE_ID}/commands",
                      {"commands": [{"code": "mode", "value": "select_room"}]},
                      token)
    print(f"1. mode=select_room: {res}")

    time.sleep(1)

    # Step 2: TODO — invia command_trans con il payload catturato in TEST B
    # Esempio (NON funzionante, placeholder):
    # body = bytes([1, room_id, 1])  # n_rooms=1, room_id, clean_times=1
    # header = bytes([0xAA, 0x00, len(body), 0x53, 0x01, 0x02])
    # payload = header + body
    # checksum = 0
    # for b in payload: checksum ^= b
    # payload += bytes([checksum])
    # payload_b64 = base64.b64encode(payload).decode()
    # res = signed_post(f"/v1.0/devices/{DEVICE_ID}/commands",
    #                   {"commands": [{"code": "command_trans", "value": payload_b64}]},
    #                   token)
    # print(f"2. command_trans: {res}")
    # time.sleep(1)

    print("2. command_trans: NON IMPLEMENTATO (richiede payload da TEST B)")

    # Step 3: switch_go = True
    res = signed_post(f"/v1.0/devices/{DEVICE_ID}/commands",
                      {"commands": [{"code": "switch_go", "value": True}]},
                      token)
    print(f"3. switch_go=True: {res}")
    print("\nSe il robot si è avviato → il comando funziona parzialmente.")
    print("Per selezionare la stanza specifica serve completare il TEST B.")


# ─────────────────────────────────────────────────────────────────────────────
# TEST D — Decodifica opcode 0x53 durante pulizia  (informativo)
#
# STATO: PARZIALMENTE FATTO
#
# Abbiamo già visto che durante la pulizia il payload 0x53 0x01 0x01 contiene
# il room_id della stanza corrente al byte 6. Questo test lo conferma
# monitorando i cambi in tempo reale.
#
# Come eseguire:
#   1. Avvia pulizia che copre più stanze
#   2. python3 test_dp_dustin.py room_monitor
# ─────────────────────────────────────────────────────────────────────────────
def test_D_room_monitor():
    print(f"\n{'='*70}")
    print("TEST D — Monitor stanza corrente in pulizia")
    print(f"{'='*70}")

    d = make_device()
    d.status()

    ROOM_NAMES = {0: "Stanza1", 1: "Stanza2", 2: "Stanza3",
                  3: "Stanza4", 4: "Stanza5", 5: "Stanza6"}
    current_room = None

    print("In ascolto. Avvia una pulizia multi-stanza.\n")
    end = time.time() + 300  # 5 minuti
    last_trigger = 0

    while time.time() < end:
        if time.time() - last_trigger > 15:
            try:
                d.set_value(16, "get_both", nowait=True)
                last_trigger = time.time()
            except Exception:
                pass

        try:
            data = d.receive()
            if data and isinstance(data, dict) and "dps" in data:
                if "15" in data["dps"]:
                    payload = data["dps"]["15"]
                    if payload:
                        raw = base64.b64decode(payload)
                        # Opcode 0x53 0x01 0x01 = stanza corrente
                        if len(raw) >= 7 and raw[3] == 0x53 and raw[4] == 0x01 and raw[5] == 0x01:
                            room_id = raw[6]
                            name = ROOM_NAMES.get(room_id, f"Room{room_id}")
                            if room_id != current_room:
                                current_room = room_id
                                ts = time.strftime("%H:%M:%S")
                                print(f"[{ts}] 🤖 Stanza corrente: {name} (id={room_id})")
        except Exception:
            pass

    d.close()


# ─────────────────────────────────────────────────────────────────────────────
# MAIN
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys

    cmd = sys.argv[1] if len(sys.argv) > 1 else "help"

    if cmd == "sniff":
        sec = int(sys.argv[2]) if len(sys.argv) > 2 else 180
        test_A_sniff_passivo(sec)

    elif cmd == "select_room":
        test_B_cattura_select_room()

    elif cmd == "clean_room":
        room_id = int(sys.argv[2]) if len(sys.argv) > 2 else 0
        test_C_cloud_clean_room(room_id)

    elif cmd == "room_monitor":
        test_D_room_monitor()

    else:
        print("""
Dustin 7100 — Test DP script

Uso:
  python3 test_dp_dustin.py <comando>

Comandi disponibili:

  sniff [secondi]     TEST A — Sniff passivo durante pulizia
                      Avvia il robot PRIMA, poi lancia questo.
                      Default: 180 secondi.

  select_room         TEST B — Cattura payload select_room  ⭐ PRIORITÀ MAX
                      Avvia, poi dall'app seleziona una stanza e premi Pulisci.
                      Cattura il payload esatto per implementare clean_rooms().

  clean_room [id]     TEST C — Testa cloud clean_rooms() dopo implementazione
                      Richiede che TEST B sia stato completato e il payload
                      implementato in map/cloud.py. Default room_id=0.

  room_monitor        TEST D — Monitora la stanza corrente durante pulizia
                      Mostra in tempo reale quale stanza sta pulendo il robot.

Prerequisiti:
  pip install tinytuya requests
  Crea un file .env nella root del progetto usando .env.example come base.
  Il robot deve essere raggiungibile su LAN (IP configurato in .env).
""")
