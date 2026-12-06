"""Phone commands for Mavae on Android: things she does on the phone she's installed on.

parse(text) returns a plan the Android app carries out natively, or None when it isn't a
phone command (then Mavae answers normally). Plans look like
    {'kind': 'phone', 'action': 'alarm', 'hour': 6, 'minute': 30, 'label': '', 'say': '...'}

Actions: alarm, timer, call, sms, navigate, open_app, torch, volume, media, dnd, ring,
battery, panel (wifi / bluetooth / settings screens Android won't let apps flip directly).
House things ("open the garage", "turn on the kitchen light") are left alone: those go to
Home Assistant.
"""
from __future__ import annotations

import re

HOUSE_WORDS = re.compile(r"\b(garage|door|doors|gate|blinds?|shades?|curtains?|windows?|lock|locks|lights?|lamps?|fan|thermostat|ac|heat|tv|television|kitchen|bedroom|living room|porch|yard)\b", re.I)
NUM_WORDS = {'a': 1, 'an': 1, 'one': 1, 'two': 2, 'three': 3, 'four': 4, 'five': 5, 'six': 6, 'seven': 7, 'eight': 8, 'nine': 9,
             'ten': 10, 'eleven': 11, 'twelve': 12, 'fifteen': 15, 'twenty': 20, 'thirty': 30, 'forty': 40, 'forty five': 45,
             'forty-five': 45, 'fifty': 50, 'sixty': 60, 'ninety': 90, 'half an': 0.5, 'half a': 0.5}
POLITE = re.compile(r"^\s*(?:hey\s+|ok(?:ay)?\s+)?(?:mavae[,!.\s]+)?(?:(?:can|could|would|will)\s+you\s+|please\s+|i\s+need\s+you\s+to\s+|go\s+ahead\s+and\s+)*", re.I)


def _num(text: str) -> float | None:
    text = text.strip().lower()
    if re.fullmatch(r'\d+(?:\.\d+)?', text):
        return float(text)
    return NUM_WORDS.get(text)


def _clean(text: str) -> str:
    text = POLITE.sub('', text or '').strip()
    return re.sub(r'[.!?]+$', '', text).strip()


def _clock(h: int, m: int, ampm: str | None) -> tuple[int, int] | None:
    if ampm:
        ampm = ampm.lower().replace('.', '')
        if h == 12:
            h = 0
        if ampm.startswith('p'):
            h += 12
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return h, m


def _spoken_time(h: int, m: int) -> str:
    suffix = 'AM' if h < 12 else 'PM'
    return f"{(h % 12) or 12}:{m:02d} {suffix}"


def parse(text: str) -> dict | None:
    t = _clean(text)
    low = t.lower()
    if not low:
        return None

    # ---- alarm: "set an alarm for 6:30 am", "wake me up at 7", "alarm 5:45 called gym"
    m = re.match(r"^(?:set\s+(?:an?\s+|my\s+)?alarm(?:\s+for)?|alarm(?:\s+for)?|wake\s+me(?:\s+up)?(?:\s+at)?)\s+(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?(?:\s+(?:tomorrow|today|tonight))?(?:\s+(?:called|named|labeled|for|to)\s+(.+))?$", low)
    if m:
        hm = _clock(int(m.group(1)), int(m.group(2) or 0), m.group(3))
        if hm:
            label = (m.group(4) or '').strip()[:60]
            return {'kind': 'phone', 'action': 'alarm', 'hour': hm[0], 'minute': hm[1], 'label': label,
                    'say': f"Alarm set for {_spoken_time(*hm)}{f' ({label})' if label else ''}. ⏰"}

    # ---- timer: "set a timer for 10 minutes", "10 minute timer for pasta", "timer 90 seconds"
    m = re.match(r"^(?:set\s+(?:a\s+)?timer\s+(?:for\s+)?|timer\s+(?:for\s+)?|start\s+a\s+)?([\w\s.-]+?)\s*(hours?|hrs?|minutes?|mins?|seconds?|secs?)(?:\s+timer)?(?:\s+(?:for|called|named)\s+(.+))?$", low)
    if m and ('timer' in low):
        n = _num(m.group(1).replace('-', ' ').strip())
        if n:
            unit = m.group(2)
            secs = int(n * (3600 if unit.startswith('h') else 60 if unit.startswith('m') else 1))
            if 1 <= secs <= 24 * 3600:
                label = (m.group(3) or '').strip()[:60]
                shown = f"{n:g} {'hour' if unit.startswith('h') else 'minute' if unit.startswith('m') else 'second'}{'s' if n != 1 else ''}"
                return {'kind': 'phone', 'action': 'timer', 'seconds': secs, 'label': label,
                        'say': f"Timer set for {shown}{f' for {label}' if label else ''}. ⏱️"}

    # ---- text message: "text Rachel I'm on my way", "send a text to Rachel saying ..."
    m = re.match(r"^(?:send\s+(?:a\s+)?(?:text|message|sms)\s+to|text|message)\s+(.+?)(?:\s+(?:saying|that|to say)\s+|[:,]\s*)(.+)$", t, re.I)
    if m and not HOUSE_WORDS.search(m.group(1)):
        who, body = m.group(1).strip(), m.group(2).strip()
        return {'kind': 'phone', 'action': 'sms', 'to': who[:60], 'message': body[:480],
                'say': f"Here's your text to {who}. Check it and tap send. 💬"}

    # ---- call: "call Rachel", "call mom on speaker", "dial 555 1234"
    m = re.match(r"^(?:call|phone|ring|dial)\s+(.+?)(?:\s+on\s+speaker(?:phone)?)?$", t, re.I)
    if (m and not re.match(r"^(?:my\s+)?phone$", m.group(1), re.I) and not HOUSE_WORDS.search(m.group(1))
            and not re.match(r"^(?:it|that|this|back|me|out|off|for|on|in)\b", m.group(1), re.I) and len(m.group(1).split()) <= 4):
        who = m.group(1).strip()
        return {'kind': 'phone', 'action': 'call', 'to': who[:60], 'say': f"Calling {who}. 📞"}

    # ---- directions: "navigate to Costco", "take me home", "directions to the airport"
    m = re.match(r"^(?:navigate|drive|take\s+me|get\s+me|directions|give\s+me\s+directions|how\s+do\s+i\s+get)\s*(?:to\s+|home\b)(.*)$", low)
    if m:
        dest = 'home' if re.search(r"\bhome\b", low) and not m.group(1).strip() else t[len(t) - len(m.group(1)):].strip()
        if dest:
            return {'kind': 'phone', 'action': 'navigate', 'destination': dest[:120], 'say': f"Starting directions to {dest}. 🗺️"}

    # ---- flashlight
    m = re.search(r"\b(?:flash\s?light|torch)\b", low)
    if m:
        on = not re.search(r"\b(off|out|stop|disable)\b", low)
        return {'kind': 'phone', 'action': 'torch', 'on': on, 'say': 'Flashlight on. 🔦' if on else 'Flashlight off.'}

    # ---- find my phone
    if re.search(r"\b(find|where'?s|where is|ring)\s+my\s+phone\b", low):
        return {'kind': 'phone', 'action': 'ring', 'say': "Ringing! Follow the sound. 🔔"}

    # ---- battery
    if re.search(r"\bbattery\b", low) and re.search(r"\b(how|what|level|left|percent|charge)\b", low):
        return {'kind': 'phone', 'action': 'battery', 'say': 'Checking the battery…'}

    # ---- do not disturb
    if re.search(r"\b(do not disturb|don'?t disturb|dnd|silence (?:my )?(?:phone|notifications))\b", low):
        on = not re.search(r"\b(off|stop|disable|turn off|end)\b", low)
        return {'kind': 'phone', 'action': 'dnd', 'on': on, 'say': 'Do Not Disturb is on. 🌙' if on else 'Do Not Disturb is off.'}

    # ---- volume (phone volume, not the TV)
    if re.search(r"\b(volume|louder|quieter|mute|unmute)\b", low) and not re.search(r"\b(tv|television|speaker in|sonos)\b", low):
        level = re.search(r"(\d{1,3})\s*(?:%|percent)", low)
        if level:
            v = max(0, min(100, int(level.group(1))))
            return {'kind': 'phone', 'action': 'volume', 'level': v, 'say': f'Volume {v}%.'}
        if re.search(r"\bunmute\b", low):
            return {'kind': 'phone', 'action': 'volume', 'mute': False, 'say': 'Unmuted. 🔊'}
        if re.search(r"\bmute\b", low):
            return {'kind': 'phone', 'action': 'volume', 'mute': True, 'say': 'Muted. 🔇'}
        if re.search(r"\b(max|all the way up|full)\b", low):
            return {'kind': 'phone', 'action': 'volume', 'level': 100, 'say': 'Volume all the way up.'}
        up = bool(re.search(r"\b(up|louder|raise|increase)\b", low))
        down = bool(re.search(r"\b(down|quieter|lower|decrease)\b", low))
        if up or down:
            return {'kind': 'phone', 'action': 'volume', 'step': 1 if up else -1, 'say': 'Louder.' if up else 'Quieter.'}

    # ---- music / media keys
    media = [(r"^(?:pause|stop)(?:\s+(?:the\s+)?(?:music|song|podcast|audio|playing|it))?$", 'pause', 'Paused. ⏸️'),
             (r"^(?:play|resume|unpause)(?:\s+(?:the\s+)?(?:music|song|podcast|audio|it))?$", 'play', 'Playing. ▶️'),
             (r"^(?:next|skip)(?:\s+(?:this\s+)?(?:song|track|one|episode))?$|^skip\s+(?:this\s+)?(?:song|track)$", 'next', 'Next one. ⏭️'),
             (r"^(?:previous|last|go\s+back(?:\s+a)?)(?:\s+(?:song|track|episode))$|^(?:previous|back)$", 'previous', 'Going back. ⏮️')]
    for pattern, key, say in media:
        if re.match(pattern, low):
            return {'kind': 'phone', 'action': 'media', 'key': key, 'say': say}

    # ---- wifi / bluetooth / settings screens (Android only lets the person flip these)
    m = re.search(r"\b(wi-?fi|bluetooth|internet|mobile data|hotspot)\b", low)
    if m and re.search(r"\b(turn|switch|open|connect|disconnect|on|off|settings)\b", low):
        panel = {'wifi': 'wifi', 'wi-fi': 'wifi', 'internet': 'internet', 'bluetooth': 'bluetooth', 'mobile data': 'internet', 'hotspot': 'hotspot'}[m.group(1)]
        return {'kind': 'phone', 'action': 'panel', 'panel': panel, 'say': f"Here are the {m.group(1)} settings. Tap to switch it."}

    # ---- open an app: "open Spotify", "launch the camera" (not "open the garage")
    m = re.match(r"^(?:open|launch|start|go to|show me)\s+(?:the\s+|my\s+)?(.+?)(?:\s+app)?$", t, re.I)
    if m and not HOUSE_WORDS.search(m.group(1)) and len(m.group(1)) <= 40 and not re.search(r"\b(page|tab|screen|list|calendar|chores?|stars?|routine)\b", m.group(1), re.I):
        name = m.group(1).strip()
        return {'kind': 'phone', 'action': 'open_app', 'app': name, 'say': f"Opening {name}."}
    return None
