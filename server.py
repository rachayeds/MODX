#!/usr/bin/env python3
"""
Phone -> MIDI Bridge Server
============================
รันที่เครื่อง PC ที่ต่อกับ MODX / DAW จริง
มือถือ (เบราว์เซอร์) เข้ามาทาง WiFi วงเดียวกัน กดปุ่มบนเว็บ -> ส่งมาที่ server นี้
-> server แปลงเป็น MIDI message จริงแล้วยิงออกพอร์ต MIDI ที่เลือกไว้

ติดตั้ง:
    pip install flask mido python-rtmidi

รัน:
    python server.py
    (ค่าเริ่มต้นจะฟังที่ 0.0.0.0:5000)

หา IP เครื่อง PC:
    Windows: ipconfig        -> ดู IPv4 Address
    Mac/Linux: ifconfig / ip addr

จากมือถือ (WiFi วงเดียวกับ PC) เปิดเบราว์เซอร์ไปที่:
    http://<IP เครื่อง PC>:5000
แล้วกด "Add to Home Screen" เพื่อให้มีไอคอนเหมือนแอป

ถ้าใช้หน้าเว็บที่ deploy บน GitHub Pages แทน (คนละโดเมนกับ server นี้)
ไฟล์นี้เปิด CORS ให้แล้ว เพื่อให้หน้า GitHub Pages เรียก API ข้ามโดเมนมาที่นี่ได้
"""

import json
import os
from flask import Flask, jsonify, request, send_from_directory

try:
    import mido
except ImportError:
    mido = None

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "buttons.json")
STATIC_DIR = os.path.join(BASE_DIR, "static")

COLS = 8
ROWS = 4
BUTTONS_PER_PAGE = COLS * ROWS

app = Flask(__name__, static_folder=STATIC_DIR, static_url_path="")


@app.after_request
def add_cors_headers(response):
    # อนุญาตให้หน้าเว็บจากโดเมนอื่น (เช่น GitHub Pages) เรียก API นี้ได้
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type"
    return response


@app.route("/<path:path>", methods=["OPTIONS"])
@app.route("/", methods=["OPTIONS"])
def cors_preflight(path=""):
    return ("", 204)

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------
def make_default_page(page_index, start_pc=0):
    buttons = []
    for i in range(BUTTONS_PER_PAGE):
        buttons.append({
            "label": f"P{page_index+1}-{i+1}",
            "sub": "PROG CHANGE",
            "type": "pc",          # pc | cc | note
            "channel": 0,
            "value": (start_pc + i) % 128,
            "cc_value": 127,
            "velocity": 100,
            "color": "#2d3b4f"
        })
    return buttons


def load_config():
    if not os.path.exists(CONFIG_FILE):
        data = {"pages": [make_default_page(0)]}
        save_config(data)
        return data
    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_config(data):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


CONFIG = load_config()

# ---------------------------------------------------------------------------
# MIDI
# ---------------------------------------------------------------------------
midi_out = None
current_port_name = None


def list_ports():
    if mido is None:
        return []
    return mido.get_output_names()


def open_port(name):
    global midi_out, current_port_name
    if mido is None:
        return False, "ยังไม่ได้ติดตั้ง mido/python-rtmidi (pip install mido python-rtmidi)"
    try:
        if midi_out:
            midi_out.close()
        midi_out = mido.open_output(name)
        current_port_name = name
        return True, f"เปิดพอร์ต {name} แล้ว"
    except Exception as e:
        return False, str(e)


def send_midi(btn_cfg):
    if midi_out is None:
        return False, "ยังไม่ได้เลือก MIDI output port (เรียก /midi/open ก่อน)"
    ch = btn_cfg.get("channel", 0)
    try:
        t = btn_cfg["type"]
        if t == "pc":
            msg = mido.Message("program_change", program=btn_cfg["value"], channel=ch)
        elif t == "cc":
            msg = mido.Message("control_change", control=btn_cfg["value"],
                                value=btn_cfg.get("cc_value", 127), channel=ch)
        elif t == "note":
            msg = mido.Message("note_on", note=btn_cfg["value"],
                                velocity=btn_cfg.get("velocity", 100), channel=ch)
        else:
            return False, f"ไม่รู้จักชนิด {t}"
        midi_out.send(msg)
        return True, str(msg)
    except Exception as e:
        return False, str(e)


# auto-open first available port on startup (สะดวกสุด)
_ports = list_ports()
if _ports:
    open_port(_ports[0])

# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/config")
def get_config():
    return jsonify(CONFIG)


@app.route("/config", methods=["POST"])
def update_config():
    global CONFIG
    CONFIG = request.get_json()
    save_config(CONFIG)
    return jsonify({"ok": True})


@app.route("/midi/ports")
def get_ports():
    return jsonify({"ports": list_ports(), "current": current_port_name})


@app.route("/midi/open", methods=["POST"])
def midi_open():
    name = request.json.get("name")
    ok, msg = open_port(name)
    return jsonify({"ok": ok, "message": msg})


@app.route("/trigger", methods=["POST"])
def trigger():
    data = request.get_json()
    page = data.get("page", 0)
    idx = data.get("index", 0)
    try:
        btn_cfg = CONFIG["pages"][page][idx]
    except (IndexError, KeyError):
        return jsonify({"ok": False, "message": "ปุ่ม/หน้าไม่ถูกต้อง"}), 400
    ok, msg = send_midi(btn_cfg)
    return jsonify({"ok": ok, "message": msg})


@app.route("/pages/add", methods=["POST"])
def add_page():
    idx = len(CONFIG["pages"])
    CONFIG["pages"].append(make_default_page(idx))
    save_config(CONFIG)
    return jsonify(CONFIG)


if __name__ == "__main__":
    print("=" * 60)
    print("Phone MIDI Controller server")
    print("MIDI ports:", list_ports())
    print("เปิดจากมือถือ (WiFi วงเดียวกัน): http://<IP เครื่องนี้>:5000")
    print("=" * 60)
    app.run(host="0.0.0.0", port=5000, debug=False)
