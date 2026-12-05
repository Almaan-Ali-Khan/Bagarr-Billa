#  Bagarr-Billa

A witty, sassy desktop AI cat companion built for **Arch Linux + Hyprland**. Bagarr Billa sits quietly in the corner of your screen, watches what you're doing, dynamically switches between meme cat reactions, roasts your late-night coding habits with text-to-speech, and opens a sleek corner terminal when summoned.

---

##  Features

* **👀 Live Screen Vision & Roasts:** Periodically glances at your active screen using lightweight in-memory captures (`grim`) and roasts your spaghetti code, terminal errors, or open tabs.
* ** Dynamic Meme Cat Reactions:** Automatically switches between custom meme cat images and animated `.gif` reactions (`idle`, `thinking`, `angry`, `argue`, `cryingorsad`, `strong`, `watcher off`, etc.) based on screen context.
* ** Text-to-Speech & Audio:** Speaks roasts aloud using `edge-tts` (`en-IN-PrabhatNeural`) and `mpv` without blocking the UI.
* ** Draggable Corner Terminal:** Opens a translucent, monospace chat drawer right in the corner via keybind (e.g., your Copilot key), complete with 20-turn conversation memory and quick header toggles (`👁` Watch, `🔊` Mute, `🗑` Clear).
* ** Cascading Gemini Model Fallback:** Automatically steps down through your configured Gemini model ladder (`gemini-3.8-flash` → `3.7-flash` → `3.5-flash-lite`) if a model is overloaded or rate-limited.
* **🛡️ Privacy & Hardware Guard:** Automatically pauses captures when private/incognito windows or password managers are focused, and alerts you locally if RAM, battery, or GPU temperatures hit critical levels.

---

##  Prerequisites (Arch Linux / Wayland)

Install the required system tools for Wayland screenshots and audio playback:

```bash
sudo pacman -S python grim mpv
```

---

## Installation

1. **Clone the repository:**
   ```bash
   git clone https://github.com ~/bagarr-billa
   cd ~/bagarr-billa
   ```

2. **Create a Python virtual environment and install dependencies:**
   ```bash
   python -m venv venv
   ./venv/bin/pip install -r requirements.txt
   ```

3. **Add your Gemini API key:**
   Get a free API key from [Google AI Studio](https://google.com), open `config.yaml`, and paste it under `gemini.api_key`:
   ```yaml
   gemini:
     api_key: "YOUR_GEMINI_API_KEY_HERE"
   ```

4. **Make the toggle script executable:**
   ```bash
   chmod +x ~/bagarr-billa/toggle.sh
   ```

---

## Hyprland Configuration

Add the following window rules and keybindings to your Hyprland config (`~/.config/hypr/hyprland.conf` or Caelestia's `~/.config/caelestia/hypr-user.lua`):

### Standard `hyprland.conf`
```ini
# Floating rules for the corner cat and terminal drawer
windowrulev2 = float, title:^(BagarrBillaCat)\$
windowrulev2 = pin, title:^(BagarrBillaCat)\(windowrulev2 = noborder, title:^(BagarrBillaCat)\)
windowrulev2 = noshadow, title:^(BagarrBillaCat)\(windowrulev2 = move 1755 915, title:^(BagarrBillaCat)\)

windowrulev2 = float, title:^(BagarrBillaTerm)\(windowrulev2 = pin, title:^(BagarrBillaTerm)\)
windowrulev2 = noborder, title:^(BagarrBillaTerm)\(windowrulev2 = move 1555 305, title:^(BagarrBillaTerm)\)

# Autostart on login
exec-once = ~/bagarr-billa/venv/bin/python ~/bagarr-billa/bagarr_billa.py

# Keybindings (Copilot key = SHIFT + code:201)
bind = SHIFT, code:201, exec, ~/bagarr-billa/toggle.sh drawer
bind = SUPER ALT, W, exec, ~/bagarr-billa/toggle.sh watcher
bind = SUPER ALT, M, exec, ~/bagarr-billa/toggle.sh voice
```

---

##  Controls & Shortcuts

| Action | Shortcut / Control |
| :--- | :--- |
| **Open / Close Corner Terminal** | `Copilot Key` (or `Esc` inside terminal) |
| **Move Avatar / Terminal** | Left-click & drag anywhere on the cat or header |
| **Pause / Resume Screen Roasts** | `Super + Alt + W` (or click `👁` in header) |
| **Mute / Unmute Voice** | `Super + Alt + M` (or click `🔊` in header) |
| **Clear Chat & Memory** | Click `🗑` in header |

---

##  Customization (`config.yaml`)

`bagarr_billa.py` reloads `config.yaml` dynamically—no restart required when editing:
* **`personality.style`:** Customize Bagarr Billa's attitude, language mix, and roast intensity.
* **`images`:** Drop any `.jpeg`, `.png`, `.webp`, or animated `.gif` into `images/` and map its trigger description in `config.yaml`.
* **`gemini.voice`:** Swap Edge-TTS voices (e.g., `en-IN-PrabhatNeural`, `hi-IN-MadhurNeural`, `en-GB-RyanNeural`).
