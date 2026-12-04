#!/bin/bash
# Usage: ./toggle.sh [watcher|voice|drawer]
MODE=$1
CONFIG=~/bagarr-billa/config.yaml

case "$MODE" in
  drawer)
    python -c 'import socket; s=socket.socket(socket.AF_UNIX); s.connect("/tmp/bagarr_billa.sock"); s.send(b"TOGGLE")'
    ;;
  watcher)
    if grep -q "screen_watcher: true" "$CONFIG"; then
      sed -i 's/screen_watcher: true/screen_watcher: false/' "$CONFIG"
      notify-send "Bagarr Billa" "Screen reading & random comments: OFF"
    else
      sed -i 's/screen_watcher: false/screen_watcher: true/' "$CONFIG"
      notify-send "Bagarr Billa" "Screen reading & random comments: ON"
    fi
    ;;
  voice)
    if grep -q "voice_enabled: true" "$CONFIG"; then
      sed -i 's/voice_enabled: true/voice_enabled: false/' "$CONFIG"
      notify-send "Bagarr Billa" "Voice output: MUTED"
    else
      sed -i 's/voice_enabled: false/voice_enabled: true/' "$CONFIG"
      notify-send "Bagarr Billa" "Voice output: UNMUTED"
    fi
    ;;
esac
