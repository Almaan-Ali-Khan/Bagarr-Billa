import asyncio, io, json, os, random, socket, subprocess, sys, threading, time, yaml, edge_tts
from google import genai
from google.genai import types
from PIL import Image, ImageChops
from PyQt6.QtCore import Qt, pyqtSignal, QObject, QSize
from PyQt6.QtGui import QPixmap, QMovie
from PyQt6.QtWidgets import (
    QApplication, QLabel, QWidget, QVBoxLayout, QHBoxLayout,
    QTextEdit, QLineEdit, QPushButton, QFrame
)

BASE_DIR = os.path.expanduser("~/bagarr-billa")
CONFIG_PATH, IMAGES_DIR, SOCK_PATH = f"{BASE_DIR}/config.yaml", f"{BASE_DIR}/images", "/tmp/bagarr_billa.sock"
AUDIO_FILE = "/tmp/bb_voice.mp3"
CHAT_HISTORY, _CLIENT_CACHE, _PREV_THUMB, _LAST_ALERT_TIME = [], (None, None), None, 0

def load_config():
    with open(CONFIG_PATH, "r") as f: return yaml.safe_load(f)

def save_config(cfg):
    with open(CONFIG_PATH, "w") as f: yaml.dump(cfg, f, sort_keys=False)

class SignalBridge(QObject):
    change_image = pyqtSignal(str)
    add_message = pyqtSignal(str, str)
    toggle_drawer = pyqtSignal()

class CatCornerWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.movie = None
        self.setWindowTitle("BagarrBillaCat")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(150, 150)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0)
        self.lbl = QLabel(); self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl.setCursor(Qt.CursorShape.OpenHandCursor); lay.addWidget(self.lbl)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle(): self.windowHandle().startSystemMove()

    def set_media(self, path):
        if self.movie: self.movie.stop(); self.movie.deleteLater(); self.movie = None
        if path.lower().endswith(".gif"):
            self.movie = QMovie(path); self.movie.setScaledSize(QSize(150, 150)); self.lbl.setMovie(self.movie); self.movie.start()
        else:
            self.lbl.setPixmap(QPixmap(path).scaled(150, 150, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

class TerminalWindow(QWidget):
    def __init__(self, bridge, close_cb):
        super().__init__()
        self.bridge, self.close_cb, self.movie = bridge, close_cb, None
        self.setWindowTitle("BagarrBillaTerm")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(350, 760)
        root = QVBoxLayout(self); root.setContentsMargins(0, 0, 0, 0)
        panel = QFrame(); panel.setObjectName("TerminalPanel")
        panel.setStyleSheet("QFrame#TerminalPanel { background-color: rgba(13, 15, 22, 245); border: 1px solid rgba(255, 166, 87, 160); border-radius: 16px; }")
        pl = QVBoxLayout(panel); pl.setContentsMargins(12, 12, 12, 12)
        top = QHBoxLayout(); self.panel_avatar = QLabel()
        title = QLabel("BAGARR BILLA<br><span style='font-size:11px; color:#8b949e; font-weight:normal;'>Drag header • Esc to hide</span>")
        title.setStyleSheet("color: #ffa657; font-size: 13px; font-weight: bold; background: transparent;")
        bs = "QPushButton { background: rgba(35,40,54,220); color: #e6edf3; border: 1px solid rgba(255,166,87,90); border-radius: 6px; padding: 4px 7px; font-size: 11px; }"
        self.watch_btn = QPushButton("👁"); self.watch_btn.setStyleSheet(bs); self.watch_btn.clicked.connect(self.toggle_watch)
        self.mute_btn = QPushButton("🔊"); self.mute_btn.setStyleSheet(bs); self.mute_btn.clicked.connect(self.toggle_mute)
        clear_btn = QPushButton("🗑"); clear_btn.setStyleSheet(bs); clear_btn.clicked.connect(self.clear_chat)
        top.addWidget(self.panel_avatar); top.addWidget(title, stretch=1); top.addWidget(self.watch_btn); top.addWidget(self.mute_btn); top.addWidget(clear_btn)
        self.chat_log = QTextEdit(); self.chat_log.setReadOnly(True)
        self.chat_log.setStyleSheet("background-color: rgba(20, 23, 33, 210); border: 1px solid rgba(255, 255, 255, 20); border-radius: 10px; padding: 8px; color: #e6edf3; font-family: monospace; font-size: 12.5px;")
        self.chat_log.setHtml("<span style='color:#8b949e;'>$ ready. ask me anything...</span>")
        wrap = QFrame(); wrap.setStyleSheet("QFrame { background-color: rgba(26, 30, 42, 255); border: 1px solid rgba(255, 166, 87, 170); border-radius: 10px; }")
        ir = QHBoxLayout(wrap); ir.setContentsMargins(8, 2, 4, 2)
        self.input_box = QLineEdit(); self.input_box.setPlaceholderText("> Type message..."); self.input_box.setMinimumHeight(34)
        self.input_box.setStyleSheet("border: none; background: transparent; color: #ffffff; font-family: monospace; font-size: 12.5px;")
        self.input_box.returnPressed.connect(self.handle_user_input)
        btn = QPushButton(">"); btn.setFixedSize(30, 30); btn.setStyleSheet("background-color: #ffa657; color: #0d0f16; border: none; border-radius: 7px; font-weight: bold;"); btn.clicked.connect(self.handle_user_input)
        ir.addWidget(self.input_box, stretch=1); ir.addWidget(btn)
        pl.addLayout(top); pl.addWidget(self.chat_log, stretch=1); pl.addWidget(wrap); root.addWidget(panel); self.sync_buttons()

    def sync_buttons(self):
        cfg = load_config(); self.watch_btn.setText("👁" if cfg["features"]["screen_watcher"] else "🙈"); self.mute_btn.setText("🔊" if cfg["features"]["voice_enabled"] else "🔇")
    def toggle_watch(self):
        cfg = load_config(); cfg["features"]["screen_watcher"] = not cfg["features"]["screen_watcher"]; save_config(cfg); self.sync_buttons()
        if not cfg["features"]["screen_watcher"]:
            self.bridge.change_image.emit(random.choice(["watch off.jpeg", "watcher off 2.jpeg"]))
            self.append_chat("Status", "Watcher PAUSED (not looking)")
        else:
            self.bridge.change_image.emit(cfg["images"]["idle"]["file"])
            self.append_chat("Status", "Watcher ON")
    def toggle_mute(self):
        cfg = load_config(); cfg["features"]["voice_enabled"] = not cfg["features"]["voice_enabled"]; save_config(cfg); self.sync_buttons(); self.append_chat("Status", f"Audio {'ON' if cfg['features']['voice_enabled'] else 'MUTED'}")
    def clear_chat(self):
        CHAT_HISTORY.clear(); self.chat_log.setHtml("<span style='color:#8b949e;'>$ memory cleared.</span>")
    def set_media(self, path):
        if self.movie: self.movie.stop(); self.movie.deleteLater(); self.movie = None
        if path.lower().endswith(".gif"):
            self.movie = QMovie(path); self.movie.setScaledSize(QSize(76, 76)); self.panel_avatar.setMovie(self.movie); self.movie.start()
        else: self.panel_avatar.setPixmap(QPixmap(path).scaled(76, 76, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
    def append_chat(self, sender, text):
        color = "#ffa657" if sender == "Bagarr Billa" else ("#ff7b72" if sender in ("Error", "Alert") else ("#8b949e" if sender == "Status" else "#79c0ff"))
        self.chat_log.append(f"<div style='margin:5px 0;'><b style='color:{color};'>{sender}:</b> {text}</div>"); self.chat_log.verticalScrollBar().setValue(self.chat_log.verticalScrollBar().maximum())
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle(): self.windowHandle().startSystemMove()
    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape: self.close_cb()
    def handle_user_input(self):
        txt = self.input_box.text().strip()
        if not txt: return
        self.input_box.clear(); self.append_chat("You", txt); self.append_chat("Status", "thinking..."); self.bridge.change_image.emit("thinking.jpeg")
        threading.Thread(target=process_query, args=(self.bridge, txt, True), daemon=True).start()

class BagarrController:
    def __init__(self, bridge):
        self.bridge, self.expanded = bridge, False
        self.cat_win = CatCornerWindow(); self.term_win = TerminalWindow(bridge, self.toggle)
        self.bridge.change_image.connect(self.update_avatar); self.bridge.add_message.connect(self.term_win.append_chat); self.bridge.toggle_drawer.connect(self.toggle)
        cfg0 = load_config(); self.update_avatar(cfg0["images"]["idle"]["file"] if cfg0["features"]["screen_watcher"] else random.choice(["watch off.jpeg", "watcher off 2.jpeg"])); self.cat_win.show()
    def update_avatar(self, filename):
        path = os.path.join(IMAGES_DIR, filename)
        if not os.path.exists(path): path = os.path.join(IMAGES_DIR, "idle.jpeg")
        if os.path.exists(path): self.cat_win.set_media(path); self.term_win.set_media(path)
    def toggle(self):
        self.expanded = not self.expanded
        if self.expanded: self.term_win.sync_buttons(); self.cat_win.hide(); self.term_win.show(); self.term_win.activateWindow(); self.term_win.input_box.setFocus()
        else: self.term_win.hide(); self.cat_win.show()

def capture_screen_in_memory():
    return subprocess.check_output(["grim", "-t", "jpeg", "-q", "80", "-s", "0.6", "-"])
def is_sensitive_window_active():
    try:
        win = json.loads(subprocess.check_output(["hyprctl", "activewindow", "-j"]).decode("utf-8"))
        return any(b in (win.get("title", "") + " " + win.get("class", "")).lower() for b in ["bitwarden", "keepass", "1password", "private browsing", "incognito", "bank", "authenticator"])
    except Exception: return False
def screen_changed_fast(img_bytes, thresh=10.0):
    global _PREV_THUMB
    thumb = Image.open(io.BytesIO(img_bytes)).convert("L").resize((64, 36))
    if _PREV_THUMB is None: _PREV_THUMB = thumb; return True
    hist = ImageChops.difference(_PREV_THUMB, thumb).histogram()
    if (sum(i * hist[i] for i in range(256)) / (64 * 36)) > thresh: _PREV_THUMB = thumb; return True
    return False
def check_system_health(bridge):
    global _LAST_ALERT_TIME
    if time.time() - _LAST_ALERT_TIME < 600: return
    try:
        mem = {k: int(v.strip().split()[0]) for k, v in (l.split(":") for l in open("/proc/meminfo"))}
        used_pct = 100 * (1 - mem["MemAvailable"] / mem["MemTotal"])
        if used_pct > 88: _LAST_ALERT_TIME = time.time(); bridge.change_image.emit("angry.gif"); bridge.add_message.emit("Alert", f"Bhai RAM {used_pct:.0f}% bhar gayi hai!"); play_meow(); return
        for b in ("/sys/class/power_supply/BAT0", "/sys/class/power_supply/BAT1"):
            if os.path.exists(b):
                cap, st = int(open(f"{b}/capacity").read().strip()), open(f"{b}/status").read().strip()
                if st == "Discharging" and cap <= 15: _LAST_ALERT_TIME = time.time(); bridge.change_image.emit("cryingorsad.jpeg"); bridge.add_message.emit("Alert", f"Battery {cap}% bachi hai!"); play_meow(); return
        gpu_temp = int(subprocess.check_output(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"], stderr=subprocess.DEVNULL).decode().strip().splitlines()[0])
        if gpu_temp >= 85: _LAST_ALERT_TIME = time.time(); bridge.change_image.emit("angry.gif"); bridge.add_message.emit("Alert", f"GPU {gpu_temp}°C pe jal raha hai bhai!"); play_meow()
    except Exception: pass
async def speak_text(text, voice):
    await edge_tts.Communicate(text, voice).save(AUDIO_FILE); subprocess.run(["mpv", "--no-video", "--really-quiet", AUDIO_FILE])
def play_meow():
    mp = os.path.join(BASE_DIR, "sounds", "meow.mp3")
    if os.path.exists(mp): subprocess.Popen(["mpv", "--no-video", "--really-quiet", mp], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def process_query(bridge, user_prompt=None, manual=False, pre_captured=None):
    global CHAT_HISTORY, _CLIENT_CACHE
    try:
        cfg = load_config(); key = cfg["gemini"]["api_key"]
        if _CLIENT_CACHE[0] != key: _CLIENT_CACHE = (key, genai.Client(api_key=key))
        client = _CLIENT_CACHE[1]
        img_part = types.Part.from_bytes(data=pre_captured if pre_captured else capture_screen_in_memory(), mime_type="image/jpeg")
        states = "\n".join([f"- {k}: {v['description']}" for k, v in cfg["images"].items()])
        persona = cfg["personality"]["style"]
        hist = ("History:\n" + "\n".join(CHAT_HISTORY[-20:]) + "\n") if cfg["features"]["chat_memory"] and CHAT_HISTORY else ""
        cmd_rule = 'If user asks to open an app or run a bash command, put it in "command", else "".' if cfg["features"]["terminal_actions"] else 'Set "command": "".'
        prompt = f"{persona}\nStates:\n{states}\n{hist}{cmd_rule}\nRespond ONLY in JSON: {{\"state\":\"key\",\"comment\":\"reply\",\"command\":\"\"}}\nUser: {user_prompt}" if (manual and user_prompt) else f"{persona}\nLook at screen. States:\n{states}\nMake a 1-sentence comment. Respond ONLY in JSON: {{\"state\":\"key\",\"comment\":\"comment\",\"command\":\"\"}}"
        last_err = ""
        for model in cfg["gemini"].get("models", ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.5-flash-lite"]):
            try:
                try: resp = client.models.generate_content(model=model, contents=[prompt, img_part], config=types.GenerateContentConfig(response_mime_type="application/json", max_output_tokens=450, thinking_config=types.ThinkingConfig(thinking_budget=0)))
                except Exception as te:
                    if "thinking" in str(te).lower() or "400" in str(te): resp = client.models.generate_content(model=model, contents=[prompt, img_part], config=types.GenerateContentConfig(response_mime_type="application/json", max_output_tokens=450))
                    else: raise te
                res = json.loads(resp.text.strip()); bridge.change_image.emit(cfg["images"].get(res.get("state", "idle"), cfg["images"]["idle"])["file"]); comment = res.get("comment", "")
                if comment:
                    bridge.add_message.emit("Bagarr Billa", comment)
                    if manual: CHAT_HISTORY.append(f"User: {user_prompt}")
                    CHAT_HISTORY.append(f"Bagarr Billa: {comment}")
                    if len(CHAT_HISTORY) > 20: CHAT_HISTORY[:] = CHAT_HISTORY[-20:]
                    if cfg["features"]["voice_enabled"]:
                        threading.Thread(target=lambda: asyncio.run(speak_text(comment, cfg["gemini"]["voice"])), daemon=True).start()
                cmd = res.get("command", "").strip()
                if cmd and cfg["features"]["terminal_actions"]: subprocess.Popen(cmd, shell=True, start_new_session=True)
                return
            except Exception as e: last_err = str(e)
        if manual: bridge.add_message.emit("Error", f"API failed: {last_err[:150]}")
    except Exception as e:
        if manual: bridge.add_message.emit("Error", f"Crash: {str(e)[:150]}")
def watcher_loop(bridge):
    while True:
        cfg = load_config(); check_system_health(bridge)
        if not cfg["features"]["screen_watcher"]: threading.Event().wait(10); continue
        threading.Event().wait(random.randint(cfg["features"]["check_interval_min"], cfg["features"]["check_interval_max"]))
        try:
            if is_sensitive_window_active(): continue
            img_bytes = capture_screen_in_memory()
            if screen_changed_fast(img_bytes): process_query(bridge, manual=False, pre_captured=img_bytes)
        except Exception as e: print("Watcher err:", e)
def socket_listener(bridge):
    if os.path.exists(SOCK_PATH): os.remove(SOCK_PATH)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(SOCK_PATH); s.listen(1)
    while True:
        c, _ = s.accept()
        if c.recv(64).decode().strip() == "TOGGLE": bridge.toggle_drawer.emit()
        c.close()
if __name__ == "__main__":
    app = QApplication(sys.argv); app.setDesktopFileName("bagarr-billa")
    b = SignalBridge(); ctrl = BagarrController(b)
    threading.Thread(target=watcher_loop, args=(b,), daemon=True).start()
    threading.Thread(target=socket_listener, args=(b,), daemon=True).start()
    sys.exit(app.exec())
