import html
import io
import json
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import date, datetime, timedelta
from datetime import time as clock_time
from functools import lru_cache
from urllib.parse import quote

import yaml
import billa_ui
import whatsapp_bridge
from google import genai
from google.genai import types
from PIL import Image, ImageChops, ImageStat
from PyQt6.QtCore import QObject, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QImageReader, QMovie, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QTextEdit, QVBoxLayout, QWidget,
)

BASE_DIR = os.path.expanduser("~/bagarr-billa")
CONFIG_PATH = os.path.join(BASE_DIR, "config.yaml")
IMAGES_DIR = os.path.join(BASE_DIR, "images")
SOCK_PATH = "/tmp/bagarr_billa.sock"
CREDENTIALS_PATH = os.path.join(BASE_DIR, "credentials.json")
TOKEN_PATH = os.path.join(BASE_DIR, "token.json")
CALENDAR_SCOPES = ["https://www.googleapis.com/auth/calendar.events"]

DEFAULT_MODELS = ["gemini-3.5-flash-lite", "gemini-3.8-flash", "gemini-3.7-flash"]
WATCH_OFF_IMAGES = ["watch off.jpeg", "watcher off 2.jpeg"]
SENSITIVE_WORDS = ("bitwarden", "keepass", "1password", "private browsing",
                   "incognito", "bank", "authenticator")
SENDER_COLORS = {"Bagarr Billa": "#ffa657", "Error": "#ff7b72",
                 "Alert": "#ff7b72", "Status": "#8b949e"}
ALERT_COOLDOWN = 600

BUTTON_STYLE = ("QPushButton { background: rgba(35,40,54,220); color: #e6edf3; "
                "border: 1px solid rgba(255,166,87,90); border-radius: 6px; "
                "padding: 4px 7px; font-size: 11px; }")

chat_history = deque(maxlen=8)


# ---------- Config ----------
_config_cache = (None, None)  # (mtime, data)


def load_config():
    """Re-parse the YAML only when the file has changed."""
    global _config_cache
    mtime = os.stat(CONFIG_PATH).st_mtime_ns
    if _config_cache[0] != mtime:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            _config_cache = (mtime, yaml.safe_load(f))
    return _config_cache[1]


def save_config(cfg):
    """Atomic write, so other threads never read a half-written file."""
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, sort_keys=False)
    os.replace(tmp, CONFIG_PATH)


def pick_image(cfg, state):
    """Random image for a mood: its main file plus any under 'more'."""
    entry = cfg["images"].get(state) or cfg["images"]["idle"]
    return random.choice([entry["file"], *entry.get("more", [])])


def resting_image(cfg):
    if cfg["features"]["screen_watcher"]:
        return pick_image(cfg, "idle")
    return random.choice(WATCH_OFF_IMAGES)


class SignalBridge(QObject):
    change_image = pyqtSignal(str)
    add_message = pyqtSignal(str, str)
    confirm_action = pyqtSignal(str, object)
    toggle_drawer = pyqtSignal()


# ---------- UI ----------
class MediaLabel(QLabel):
    """Shows an image or GIF. GIFs pause while hidden to save CPU."""

    def __init__(self, size):
        super().__init__()
        self.size_px = size
        self.gif = None
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def show_media(self, path):
        if self.gif:
            self.gif.stop()
            self.gif.deleteLater()
            self.gif = None
        if path.lower().endswith(".gif"):
            self.gif = QMovie(path)
            self.gif.setScaledSize(QImageReader(path).size().scaled(
                self.size_px, self.size_px, Qt.AspectRatioMode.KeepAspectRatio))
            self.setMovie(self.gif)
            self.gif.start()
            self.gif.setPaused(not self.isVisible())
        else:
            self.setPixmap(QPixmap(path).scaled(
                self.size_px, self.size_px,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))

    def showEvent(self, event):
        if self.gif:
            self.gif.setPaused(False)
        super().showEvent(event)

    def hideEvent(self, event):
        if self.gif:
            self.gif.setPaused(True)
        super().hideEvent(event)


class FloatingWindow(QWidget):
    """Frameless, translucent, always-on-top window you can drag."""

    def __init__(self, title, width, height):
        super().__init__()
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(width, height)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(0, 0, 0, 0)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()


class CatCornerWindow(FloatingWindow):
    def __init__(self):
        super().__init__("BagarrBillaCat", 150, 150)
        self.avatar = MediaLabel(150)
        self.avatar.setCursor(Qt.CursorShape.OpenHandCursor)
        self.root.addWidget(self.avatar)


class TerminalWindow(FloatingWindow):
    def __init__(self, bridge, close_cb):
        super().__init__("BagarrBillaTerm", 350, 760)
        self.bridge = bridge
        self.close_cb = close_cb
        self.pending_action = None

        panel = QFrame()
        panel.setObjectName("TerminalPanel")
        panel.setStyleSheet(
            "QFrame#TerminalPanel { background-color: rgba(13,15,22,245); "
            "border: 1px solid rgba(255,166,87,160); border-radius: 16px; }")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.addLayout(self._build_header())
        self.chat_log = QTextEdit()
        self.chat_log.setReadOnly(True)
        self.chat_log.setStyleSheet(
            "background-color: rgba(20,23,33,210); border: 1px solid rgba(255,255,255,20); "
            "border-radius: 10px; padding: 8px; color: #e6edf3; "
            "font-family: monospace; font-size: 12.5px;")
        self.chat_log.setHtml("<span style='color:#8b949e;'>$ ready. ask me anything...</span>")
        layout.addWidget(self.chat_log, stretch=1)
        layout.addWidget(self._build_input())
        self.root.addWidget(panel)
        self.sync_buttons()

    def _build_header(self):
        header = QHBoxLayout()
        self.avatar = MediaLabel(76)
        title = QLabel("BAGARR BILLA<br><span style='font-size:11px; color:#8b949e; "
                       "font-weight:normal;'>Drag header • Esc to hide</span>")
        title.setStyleSheet("color: #ffa657; font-size: 13px; font-weight: bold; "
                            "background: transparent;")
        header.addWidget(self.avatar)
        header.addWidget(title, stretch=1)

        def button(text, slot):
            btn = QPushButton(text)
            btn.setStyleSheet(BUTTON_STYLE)
            btn.clicked.connect(slot)
            header.addWidget(btn)
            return btn

        self.watch_btn = button("👁", self.toggle_watcher)
        button("🗑", self.clear_chat)
        return header

    def _build_input(self):
        wrap = QFrame()
        wrap.setStyleSheet("QFrame { background-color: rgb(26,30,42); "
                           "border: 1px solid rgba(255,166,87,170); border-radius: 10px; }")
        row = QHBoxLayout(wrap)
        row.setContentsMargins(8, 2, 4, 2)
        self.input_box = QLineEdit()
        self.input_box.setPlaceholderText("> Type message...")
        self.input_box.setMinimumHeight(34)
        self.input_box.setStyleSheet("border: none; background: transparent; color: #fff; "
                                     "font-family: monospace; font-size: 12.5px;")
        self.input_box.returnPressed.connect(self.handle_user_input)
        send = QPushButton(">")
        send.setFixedSize(30, 30)
        send.setStyleSheet("background-color: #ffa657; color: #0d0f16; border: none; "
                           "border-radius: 7px; font-weight: bold;")
        send.clicked.connect(self.handle_user_input)
        row.addWidget(self.input_box, stretch=1)
        row.addWidget(send)
        return wrap

    def sync_buttons(self):
        features = load_config()["features"]
        self.watch_btn.setText("👁" if features["screen_watcher"] else "🙈")

    def toggle_watcher(self):
        cfg = load_config()
        enabled = not cfg["features"]["screen_watcher"]
        cfg["features"]["screen_watcher"] = enabled
        save_config(cfg)
        self.sync_buttons()
        self.bridge.change_image.emit(resting_image(cfg))
        self.append_chat("Status", "Watcher ON" if enabled else "Watcher PAUSED (not looking)")

    def clear_chat(self):
        chat_history.clear()
        self.pending_action = None
        self.chat_log.setHtml("<span style='color:#8b949e;'>$ memory cleared.</span>")

    def append_chat(self, sender, text):
        color = SENDER_COLORS.get(sender, "#79c0ff")
        self.chat_log.append(f"<div style='margin:5px 0;'><b style='color:{color};'>"
                             f"{sender}:</b> <span style='white-space:pre-wrap;'>{html.escape(str(text))}</span></div>")
        bar = self.chat_log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def ask_confirmation(self, description, action):
        self.pending_action = action
        self.append_chat("Status", f"{description}  (type y to confirm)")

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close_cb()

    def handle_user_input(self):
        text = self.input_box.text().strip()
        if not text:
            return
        self.input_box.clear()
        self.append_chat("You", text)

        action, self.pending_action = self.pending_action, None
        if action and text.lower() in ("y", "yes"):
            action()
            return

        if load_config()["features"]["terminal_actions"]:
            app = open_app_locally(text)
            if app:
                self.append_chat("Status", f"Opened {app}")
                return

        self.append_chat("Status", "thinking...")
        self.bridge.change_image.emit(pick_image(load_config(), "thinking"))
        threading.Thread(target=process_query, args=(self.bridge, text), daemon=True).start()


class BagarrController:
    def __init__(self, bridge):
        self.expanded = False
        self.cat_win = CatCornerWindow()
        self.term_win = TerminalWindow(bridge, self.toggle)
        bridge.change_image.connect(self.update_avatar)
        bridge.add_message.connect(self.term_win.append_chat)
        bridge.confirm_action.connect(self.term_win.ask_confirmation)
        bridge.toggle_drawer.connect(self.toggle)
        self.update_avatar(resting_image(load_config()))
        self.cat_win.show()

    def update_avatar(self, filename):
        path = os.path.join(IMAGES_DIR, filename)
        if not os.path.exists(path):
            path = os.path.join(IMAGES_DIR, "idle.jpeg")
        if os.path.exists(path):
            self.cat_win.avatar.show_media(path)
            self.term_win.avatar.show_media(path)

    def toggle(self):
        self.expanded = not self.expanded
        if self.expanded:
            self.term_win.sync_buttons()
            self.cat_win.hide()
            self.term_win.show()
            self.term_win.activateWindow()
            self.term_win.input_box.setFocus()
        else:
            self.term_win.hide()
            self.cat_win.show()


# ---------- Screen ----------
def capture_screen():
    return subprocess.check_output(["grim", "-t", "jpeg", "-q", "65", "-s", "0.4", "-"], timeout=10)


def is_sensitive_window_active():
    try:
        win = json.loads(subprocess.check_output(["hyprctl", "activewindow", "-j"], timeout=5))
        name = f"{win.get('title', '')} {win.get('class', '')}".lower()
        return any(word in name for word in SENSITIVE_WORDS)
    except Exception:
        return True  # if we can't tell, don't capture


_previous_thumb = None


def screen_changed(jpeg, threshold=10.0):
    global _previous_thumb
    img = Image.open(io.BytesIO(jpeg))
    img.draft("L", (64, 36))  # cheap low-res JPEG decode
    thumb = img.convert("L").resize((64, 36))
    if _previous_thumb is not None:
        difference = ImageStat.Stat(ImageChops.difference(_previous_thumb, thumb)).mean[0]
        if difference <= threshold:
            return False
    _previous_thumb = thumb
    return True


# ---------- Commands ----------
def run_command(command):
    subprocess.Popen(command, shell=True, start_new_session=True)


def open_app_locally(text):
    """Handle 'open <app>' instantly, without an API call."""
    words = text.lower().split()
    if len(words) == 2 and words[0] == "open" and shutil.which(words[1]):
        subprocess.Popen([words[1]], start_new_session=True)
        return words[1]


# ---------- Google Calendar ----------
def get_calendar_service():
    # Imported here so the app still starts without these packages
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, CALENDAR_SCOPES)
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            creds = None  # login expired, sign in again
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, CALENDAR_SCOPES)
        creds = flow.run_local_server(port=0)  # opens the browser
    with open(TOKEN_PATH, "w") as f:
        f.write(creds.to_json())
    return build("calendar", "v3", credentials=creds)


def build_event(event, timezone):
    """Validate Gemini's event and convert it to the Calendar API format."""
    title = str(event["title"]).strip()
    day = date.fromisoformat(event["date"])
    body = {"summary": title}
    if event.get("time"):
        start = datetime.combine(day, clock_time.fromisoformat(event["time"]))
        end = start + timedelta(hours=1)
        body["start"] = {"dateTime": start.isoformat(), "timeZone": timezone}
        body["end"] = {"dateTime": end.isoformat(), "timeZone": timezone}
        when = start.strftime("%a %d %b %Y, %H:%M")
    else:  # all-day event; the end date is exclusive
        body["start"] = {"date": day.isoformat()}
        body["end"] = {"date": (day + timedelta(days=1)).isoformat()}
        when = day.strftime("%a %d %b %Y, all day")
    if event.get("yearly"):
        body["recurrence"] = ["RRULE:FREQ=YEARLY"]
        when += ", every year"
    return body, f"Add '{title}' on {when}?"


def add_event(bridge, body):
    try:
        created = get_calendar_service().events().insert(calendarId="primary", body=body).execute()
        bridge.add_message.emit("Status", f"Added to Calendar: {body['summary']}")
        subprocess.Popen(["xdg-open", created["htmlLink"]])
    except Exception as e:
        bridge.add_message.emit("Error", f"Calendar: {str(e)[:150]}")


# ---------- WhatsApp ----------
def has_whatsapp_app():
    """True if a desktop app is registered for whatsapp: links."""
    try:
        query = ["xdg-mime", "query", "default", "x-scheme-handler/whatsapp"]
        return bool(subprocess.check_output(query, timeout=5).strip())
    except Exception:
        return False


def build_whatsapp(request, contacts):
    """Return a click-to-chat link and the confirmation question."""
    name = str(request.get("to") or "").strip()
    message = str(request["message"]).strip()
    numbers = {k.lower(): re.sub(r"\D", "", str(v)) for k, v in contacts.items()}
    number = numbers.get(name.lower())
    if number:
        base = "whatsapp://send" if has_whatsapp_app() else "https://web.whatsapp.com/send"
        url = f"{base}?phone={number}&text={quote(message)}"
        return url, f'Open WhatsApp chat with {name}, message "{message}"?'
    base = "whatsapp://send" if has_whatsapp_app() else "https://wa.me/"
    url = f"{base}?text={quote(message)}"
    return url, f'No number saved for "{name}". Open WhatsApp and pick the chat for "{message}"?'


# ---------- System health ----------
def check_memory():
    with open("/proc/meminfo") as f:
        mem = {key: int(value.split()[0]) for key, value in (line.split(":") for line in f)}
    used = 100 * (1 - mem["MemAvailable"] / mem["MemTotal"])
    if used > 88:
        return "angry.gif", f"Bhai RAM {used:.0f}% bhar gayi hai!"


def check_battery():
    for name in ("BAT0", "BAT1"):
        base = f"/sys/class/power_supply/{name}"
        if os.path.exists(base):
            with open(f"{base}/capacity") as cap, open(f"{base}/status") as status:
                level, state = int(cap.read()), status.read().strip()
            if state == "Discharging" and level <= 15:
                return "cryingorsad.jpeg", f"Battery {level}% bachi hai!"


def check_gpu():
    if not shutil.which("nvidia-smi"):
        return
    output = subprocess.check_output(
        ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
        stderr=subprocess.DEVNULL, timeout=5)
    temp = int(float(output.split()[0]))
    if temp >= 85:
        return "angry.gif", f"GPU {temp}°C pe jal raha hai bhai!"


_last_alert = 0.0


def check_system_health(bridge):
    global _last_alert
    if time.time() - _last_alert < ALERT_COOLDOWN:
        return
    for check in (check_memory, check_battery, check_gpu):
        try:
            alert = check()
        except Exception as e:
            print(f"{check.__name__} failed:", e)
            continue
        if alert:
            _last_alert = time.time()
            bridge.change_image.emit(alert[0])
            bridge.add_message.emit("Alert", alert[1])
            return


# ---------- Gemini ----------
@lru_cache(maxsize=1)
def get_client(api_key):
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=15000))


def build_prompt(cfg, user_prompt):
    persona = cfg["personality"]["style"]
    states = "\n".join(f"- {k}: {v['description']}" for k, v in cfg["images"].items())
    reply_format = 'Respond ONLY in JSON: {"state":"key","comment":"reply","command":"","event":null,"whatsapp":null}'
    if user_prompt is None:
        return f"{persona}\nLook at screen. States:\n{states}\nMake a 1-sentence comment. {reply_format}"

    history = ""
    if cfg["features"]["chat_memory"] and chat_history:
        history = "History:\n" + "\n".join(chat_history) + "\n"
    command_rule = ('If user asks to open an app or run a bash command, put it in "command", else "".'
                    if cfg["features"]["terminal_actions"] else 'Set "command": "".')
    event_rule = (
        f"Now it is {datetime.now():%A, %d %B %Y, %H:%M}. If the user asks to add a task, reminder, "
        'birthday or event to their calendar, set "event" to {"title":"...","date":"YYYY-MM-DD",'
        '"time":"HH:MM, or empty for all day","yearly":true for birthdays, else false}. '
        "If the date is missing, ask for it instead. Don't say it is added yet, "
        "because the user still has to confirm.")
    names = ", ".join(cfg.get("contacts") or {}) or "none"
    whatsapp_rule = (
        f"Saved contacts: {names}. Only if the user asks you to write or send a WhatsApp message, "
        'set "whatsapp" to {"to":"contact name","message":"..."}, else null. The message is written '
        "as the user, with no roast or cat persona. Don't say it is sent.")
    return (f"{persona}\nStates:\n{states}\n{history}{command_rule}\n{event_rule}\n{whatsapp_rule}\n"
            f"{reply_format}\nUser: {user_prompt}")


def generate(client, model, contents):
    level = "minimal" if "flash-lite" in model else "low"
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        max_output_tokens=2048,
        thinking_config=types.ThinkingConfig(thinking_level=level),
    )
    return client.models.generate_content(model=model, contents=contents, config=config)


def ask_gemini(cfg, contents):
    """Try each model in order and return the first valid JSON reply."""
    client = get_client(cfg["gemini"]["api_key"])
    last_error = None
    models = cfg["gemini"].get("models", DEFAULT_MODELS)
    for model in sorted(models, key=lambda m: "flash-lite" not in m):  # Flash-Lite first
        try:
            reply = json.loads(generate(client, model, contents).text)
            if isinstance(reply, dict):
                return reply
            last_error = "reply was not a JSON object"
        except Exception as e:
            last_error = e
    raise RuntimeError(last_error)


def process_query(bridge, user_prompt=None, screenshot=None):
    """user_prompt is None for automatic screen comments."""
    manual = user_prompt is not None
    try:
        cfg = load_config()
        start = time.perf_counter()
        if screenshot is None and not is_sensitive_window_active():
            screenshot = capture_screen()
        contents = [build_prompt(cfg, user_prompt)]
        if screenshot:
            contents.append(types.Part.from_bytes(data=screenshot, mime_type="image/jpeg"))
            contents.append("A screenshot of his screen is attached.")
        else:
            contents.append("No screenshot is attached, so don't claim to see the screen.")
        captured = time.perf_counter()

        reply = ask_gemini(cfg, contents)
        print(f"capture {captured - start:.2f}s, Gemini {time.perf_counter() - captured:.2f}s")

        image = pick_image(cfg, reply.get("state"))
        bridge.change_image.emit(image)
        comment = reply.get("comment") or ""
        if comment:
            bridge.add_message.emit("Bagarr Billa", comment)
            if manual:
                chat_history.append(f"User: {user_prompt}")
            chat_history.append(f"Bagarr Billa: {comment}")

        # Never run commands from automatic comments: on-screen text could inject them
        command = (reply.get("command") or "").strip()
        event = reply.get("event")
        if manual and event:
            timezone = cfg.get("calendar", {}).get("timezone", "Asia/Kolkata")
            body, question = build_event(event, timezone)
            bridge.confirm_action.emit(question, lambda: threading.Thread(
                target=add_event, args=(bridge, body), daemon=True).start())
        elif manual and reply.get("whatsapp"):
            url, question = build_whatsapp(reply["whatsapp"], cfg.get("contacts") or {})
            bridge.confirm_action.emit(question, lambda: subprocess.Popen(["xdg-open", url]))
        elif manual and command and cfg["features"]["terminal_actions"]:
            if cfg["features"].get("confirm_commands", True):
                bridge.confirm_action.emit(f"Run this? {command}", lambda: run_command(command))
            else:
                run_command(command)
    except Exception as e:
        print("Query error:", e)
        if manual:
            bridge.add_message.emit("Error", str(e)[:150])
            bridge.change_image.emit("idle.jpeg")


# ---------- Background threads ----------
def watcher_loop(bridge):
    while True:
        try:
            check_system_health(bridge)
            features = load_config()["features"]
            if not features["screen_watcher"]:
                time.sleep(10)
                continue
            time.sleep(random.randint(features["check_interval_min"],
                                      features["check_interval_max"]))
            # Check again: the watcher may have been paused while we slept
            if not load_config()["features"]["screen_watcher"] or is_sensitive_window_active():
                continue
            shot = capture_screen()
            if screen_changed(shot):
                process_query(bridge, screenshot=shot)
        except Exception as e:
            print("Watcher error:", e)
            time.sleep(10)


def socket_listener(bridge):
    if os.path.exists(SOCK_PATH):
        os.remove(SOCK_PATH)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(SOCK_PATH)
        server.listen(1)
        while True:
            conn, _ = server.accept()
            with conn:
                if conn.recv(64).strip() == b"TOGGLE":
                    bridge.toggle_drawer.emit()


def main():
    app = QApplication(sys.argv)
    app.setDesktopFileName("bagarr-billa")
    bridge = SignalBridge()
    billa_ui.install(TerminalWindow)
    controller = BagarrController(bridge)  # keep a reference alive
    for target in (watcher_loop, socket_listener):
        threading.Thread(target=target, args=(bridge,), daemon=True).start()
    whatsapp_bridge.start(bridge, load_config, ask_gemini, IMAGES_DIR, BASE_DIR)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
