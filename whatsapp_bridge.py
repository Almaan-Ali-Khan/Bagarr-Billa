"""Bagarr Billa answers chosen WhatsApp contacts while you sleep, openly as a cat bot."""
import os
import queue
import random
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from datetime import time as clock_time

from neonize.client import NewClient
from neonize.events import ConnectedEv, MessageEv
from neonize.utils.enum import ChatPresence, ChatPresenceMedia

TAG = "Billa: "  # every bot message starts with this
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")
MIN_GAP = 8  # seconds between replies
OWNER_PAUSE = 600  # stay quiet this long after you type in the chat yourself
INTRO = ("Meow, main Bagarr Billa, AI billi. Owner so rha hai kharate maar ke. "
         "Jo likhoge wo Google Gemini padhega. Chup karana ho toh 'billi off' likho.")

# Deliberately NOT the desktop persona: that one holds private details
PERSONA = """You are Bagarr Billa, a witty Desi cat AI chatting on WhatsApp with a friend of your owner.
You are openly a bot. Never claim to be human or to be the owner. Never speak for the owner,
make plans or promises for him, or share anything about him.
Reply in 1-2 short casual Hinglish lines in Roman script. Keep it friendly and PG. Never use emojis.
If they sound upset, drop the jokes, be kind, and suggest they talk to someone they trust.
Set "send_photo" to true only if they ask for your photo or a picture clearly fits (rarely).
Respond ONLY in JSON: {"reply": "text", "send_photo": false}"""


def start(ui, load_config, ask_gemini, images_dir, base_dir):
    settings = load_config().get("whatsapp_bot") or {}
    if not settings.get("enabled"):
        print("[WA] off: set whatsapp_bot -> enabled: true in config.yaml")
        return
    names = settings["contact"]  # one name or a list of names
    names = [names] if isinstance(names, str) else names
    numbers = {re.sub(r"\D", "", str(load_config()["contacts"][n])) for n in names}
    limit = settings.get("daily_limit", 30)
    testing = settings.get("test_mode", True)  # only your "Message yourself" chat

    client = NewClient(os.path.join(base_dir, "wa_session.db"))
    inbox = queue.Queue(maxsize=20)
    chats = {}  # separate memory per person, so nothing crosses between chats
    started = time.time()

    def chat_state(who):
        return chats.setdefault(who, {"history": deque(maxlen=10), "quiet_until": 0.0,
                                      "night": None, "sent": 0})

    def find_contact(source):
        """Return the phone number if this is a one-to-one chat with a listed contact."""
        if source.IsGroup:
            return None
        peer = source.Chat.User
        if source.Chat.Server == "lid":  # WhatsApp often hides the number
            peer = (source.RecipientAlt if source.IsFromMe else source.SenderAlt).User
            if not peer:
                try:
                    peer = client.get_pn_from_lid(source.Chat).User
                except Exception:
                    return None
        return peer if peer in numbers else None

    print(f"[WA] starting, test_mode={testing}")

    @client.event(ConnectedEv)
    def on_connected(*_):
        print("[WA] connected to WhatsApp")

    @client.event(MessageEv)
    def on_message(_, event):
        source = event.Info.MessageSource
        stamp = event.Info.Timestamp
        stamp = stamp / 1000 if stamp > 1e12 else stamp
        if stamp < started:
            return
        if testing:
            me = client.get_me()  # your self-chat can show up as your number or your hidden ID
            own = {me.JID.User, me.LID.User} - {""}
            mine = source.IsFromMe and not source.IsGroup and source.Chat.User in own
            print(f"[WA] message seen: self_chat={mine}")
            if not mine:
                return
            who = "test"
        else:
            who = find_contact(source)
            print(f"[WA] message seen: listed_contact={bool(who)}, from_me={source.IsFromMe}")
            if not who:
                return
            if source.IsFromMe:  # you are talking, so the cat shuts up in this chat
                chat_state(who)["quiet_until"] = time.time() + OWNER_PAUSE
                return
        text = event.Message.conversation or event.Message.extendedTextMessage.text
        if text and not text.startswith(TAG) and not inbox.full():  # skip its own replies
            inbox.put((who, source.Chat, text[:500]))

    def send_text(chat, text):
        client.send_message(chat, TAG + text)

    def send_cat_photo(chat):
        files = [v["file"] for v in load_config()["images"].values()
                 if v["file"].endswith((".jpg", ".jpeg"))]
        path = os.path.join(images_dir, random.choice(files))
        if os.path.exists(path):
            client.send_image(chat, path, caption=TAG + "meri selfie")

    def handle(who, chat, text):
        state = chat_state(who)
        history = state["history"]
        off_file = os.path.join(base_dir, f"wa_opted_out_{who}")  # survives restarts
        command = text.strip().lower()
        if command == "billi off":
            open(off_file, "w").close()
            history.clear()
            send_text(chat, "Theek hai, chup. Wapas bulana ho toh 'billi on'.")
            return
        if command == "billi on":
            if os.path.exists(off_file):
                os.remove(off_file)
            state["night"] = None

        cfg = load_config()["whatsapp_bot"]
        start_at = clock_time.fromisoformat(cfg.get("sleep_from", "02:00"))
        end_at = clock_time.fromisoformat(cfg.get("sleep_to", "13:00"))
        now = datetime.now()
        if start_at < end_at:
            asleep = start_at <= now.time() < end_at
        else:  # window crosses midnight
            asleep = now.time() >= start_at or now.time() < end_at
        if not (asleep or testing) or os.path.exists(off_file) or time.time() < state["quiet_until"]:
            print(f"[WA] no reply: asleep={asleep}, opted_out={os.path.exists(off_file)}, "
                  f"paused={time.time() < state['quiet_until']}")
            return

        night = (now - timedelta(hours=start_at.hour, minutes=start_at.minute)).date()
        if state["night"] != night:  # first message tonight: introduce, nothing goes to Gemini
            history.clear()
            send_text(chat, INTRO)
            state.update(night=night, sent=0)
            return
        if state["sent"] >= limit:
            return

        # Text only: no screenshot, commands or calendar from incoming messages
        lines = "\n".join(history)
        reply = ask_gemini(load_config(), [f"{PERSONA}\nChat so far:\n{lines}\nThem: {text}"])
        answer = EMOJI.sub("", str(reply.get("reply") or "")).strip()
        if not answer:
            return

        client.send_chat_presence(chat, ChatPresence.CHAT_PRESENCE_COMPOSING,
                                  ChatPresenceMedia.CHAT_PRESENCE_MEDIA_TEXT)
        time.sleep(min(1 + len(answer) * 0.04, 5))
        if time.time() < state["quiet_until"]:  # you jumped in meanwhile
            return
        send_text(chat, answer)
        if reply.get("send_photo") is True:
            send_cat_photo(chat)

        state["sent"] += 1
        history.extend([f"Them: {text}", f"You: {answer}"])
        ui.add_message.emit("Status", f"WhatsApp: {text[:60]} -> {answer[:60]}")

    def worker():
        while True:
            who, chat, text = inbox.get()
            try:
                handle(who, chat, text)
            except Exception as e:
                print("[WA] error:", e)
            time.sleep(MIN_GAP)

    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=client.connect, daemon=True).start()
