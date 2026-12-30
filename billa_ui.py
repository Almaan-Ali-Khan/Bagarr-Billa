"""New look for the chat window. Remove the install() line to get the old one back."""
from PyQt6.QtCore import QRect, QRectF, Qt
from PyQt6.QtGui import QPainterPath, QRegion
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

BUBBLES = {  # sender: background, text colour
    "You": ("#ffa657", "#14161f"),
    "Bagarr Billa": ("#232838", "#eef1f6"),
    "Error": ("#3a1f25", "#ffb4ad"),
    "Alert": ("#3a1f25", "#ffb4ad"),
}
CHIP = ("QPushButton { background: #1b2030; color: #c9d1d9; border: 1px solid #343b50; "
        "border-radius: 13px; padding: 5px 8px; font-size: 11px; } "
        "QPushButton:hover { border-color: #ffa657; color: #ffa657; }")
# Button label: message. A trailing space means "type it in, let me finish"
QUICK = {
    "Roast me": "roast me",
    "Fix error": "look at my screen and help me fix the error",
    "Remind me": "add to my calendar: ",
    "WhatsApp": "send whatsapp to ",
}


def chip(text, slot):
    button = QPushButton(text)
    button.setStyleSheet(CHIP)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    button.clicked.connect(slot)
    return button


def send(win, text):
    win.input_box.setText(text)
    if text.endswith(" "):
        win.input_box.setFocus()
    else:
        win.handle_user_input()


def set_status(win):
    if hasattr(win, "title_label"):
        on = win.watch_btn.text() == "👁"
        colour, label = ("#7ee787", "watching") if on else ("#8b949e", "not looking")
        win.title_label.setText(
            "<span style='font-size:15px; color:#ffa657;'><b>Bagarr Billa</b></span><br>"
            f"<span style='font-size:11px; color:{colour};'>● {label}</span>")


def build(win):
    panel = win.root.itemAt(0).widget()
    layout = panel.layout()
    header = layout.itemAt(0).layout()
    win.title_label = header.itemAt(1).widget()
    set_status(win)

    win.avatar.size_px = 64
    win.avatar.setFixedSize(64, 64)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, 64, 64), 32, 32)
    win.avatar.setMask(QRegion(path.toFillPolygon().toPolygon()))

    body = QWidget()
    body.setStyleSheet("background: transparent;")
    win.messages = QVBoxLayout(body)
    win.messages.setContentsMargins(2, 2, 6, 2)
    win.messages.setSpacing(8)
    win.messages.addStretch()  # messages sit at the bottom
    scroll = QScrollArea()
    scroll.setWidget(body)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setStyleSheet(
        "QScrollArea { border: none; background: transparent; } "
        "QScrollBar:vertical { width: 4px; background: transparent; } "
        "QScrollBar::handle:vertical { background: #3b4258; border-radius: 2px; } "
        "QScrollBar::add-line, QScrollBar::sub-line { height: 0; }")
    bar = scroll.verticalScrollBar()
    bar.rangeChanged.connect(lambda _, top: bar.setValue(top))
    layout.replaceWidget(win.chat_log, scroll)
    layout.setStretchFactor(scroll, 1)
    win.chat_log.hide()

    chips = QHBoxLayout()
    for label, text in QUICK.items():
        chips.addWidget(chip(label, lambda _, t=text: send(win, t)))
    layout.insertLayout(2, chips)

    win.typing = None
    append_chat(win, "Bagarr Billa", "Meow. Bol, aaj kya bigaadna hai?")


def add_row(win, widget, side):
    row = QWidget()
    box = QHBoxLayout(row)
    box.setContentsMargins(0, 0, 0, 0)
    if side != "left":
        box.addStretch()
    box.addWidget(widget)
    if side != "right":
        box.addStretch()
    win.messages.addWidget(row)
    return row


def confirm_buttons(win):
    holder = QWidget()
    box = QHBoxLayout(holder)
    box.setContentsMargins(0, 0, 0, 0)

    def answer(yes):
        holder.setEnabled(False)
        if win.pending_action is None:  # already answered by typing
            return
        if yes:
            send(win, "y")
        else:
            win.pending_action = None
            append_chat(win, "Status", "Cancelled")

    box.addWidget(chip("Yes, do it", lambda _: answer(True)))
    box.addWidget(chip("No", lambda _: answer(False)))
    add_row(win, holder, "left")


def append_chat(win, sender, text):
    text = str(text)
    if win.typing and sender != "You":
        win.typing.deleteLater()
        win.typing = None

    confirm = text.endswith("(type y to confirm)")
    text = text.removesuffix("(type y to confirm)").strip()
    label = QLabel("meow... soch raha hoon" if text == "thinking..." else text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

    if sender == "Status" and not confirm:
        label.setStyleSheet("color: #8b949e; font-size: 11px;")
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        side = "centre"
    else:
        back, fore = BUBBLES.get(sender, BUBBLES["Bagarr Billa"])
        label.setStyleSheet(f"background: {back}; color: {fore}; border-radius: 12px; "
                            "padding: 8px 11px; font-size: 13px;")
        side = "right" if sender == "You" else "left"

    label.ensurePolished()
    area = label.fontMetrics().boundingRect(
        QRect(0, 0, 232, 10000), Qt.TextFlag.TextWordWrap, label.text())
    label.setFixedWidth(min(264, area.width() + 30))

    row = add_row(win, label, side)
    if text == "thinking...":
        win.typing = row
    if confirm:
        confirm_buttons(win)


def clear_chat(win):
    from __main__ import chat_history
    chat_history.clear()
    win.pending_action = None
    win.typing = None
    while win.messages.count() > 1:
        win.messages.takeAt(1).widget().deleteLater()
    append_chat(win, "Status", "memory cleared")


def install(window_class):
    old_init, old_sync = window_class.__init__, window_class.sync_buttons

    def __init__(self, *args):
        old_init(self, *args)
        build(self)

    def sync_buttons(self):
        old_sync(self)
        set_status(self)

    window_class.__init__ = __init__
    window_class.sync_buttons = sync_buttons
    window_class.append_chat = append_chat
    window_class.clear_chat = clear_chat