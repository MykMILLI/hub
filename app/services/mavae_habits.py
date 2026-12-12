"""Mavae learns each person's routines from what they ask her, and offers them at the right time
("It's about 7:30. Want the weather, like most mornings?"). She only ever offers; she never acts on
her own. Everyone can see what she has noticed about them and make her forget any of it.

A routine is something a person asked about on at least three different days, at about the same time
of day, in the last six weeks. Kids are only offered kid things (stories, chores, stars, music).
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from .. import db
from ..models import MavaeConversation, MavaeHabit, MavaeTurn

WINDOW_DAYS = 42
MIN_DAYS = 3
NEAR_MINUTES = 45

# key, how it's described, what to ask her when they accept, kids too?, pattern
TOPICS = [
    ('weather', 'the weather', "What's the weather today?", True,
     r"\b(?:weather|forecast|rain|snow|temperature|how (?:hot|cold)|umbrella|jacket)\b"),
    ('day', 'your day at home', "What's going on at home today?", True,
     r"\b(?:what(?:'s| is) (?:going on|happening|on) (?:today|tonight)|my day|today'?s plan|agenda|calendar)\b"),
    ('sports', 'the scores', 'How did my teams do, and who plays today?', False,
     r"\b(?:score|scores|game|games|play(?:s|ing)? tonight|did .* win|cavs|browns|guardians)\b"),
    ('news', 'the news', "What's in the news today?", False, r"\b(?:news|headlines|what(?:'s| is) happening in the world)\b"),
    ('story', 'a story', 'Tell me a bedtime story', True, r"\b(?:story|stories|read (?:me|us)|bedtime book)\b"),
    ('music', 'some music', 'Play some music', True, r"\b(?:play (?:some )?music|playlist|play (?:a )?song)\b"),
    ('shopping', 'the grocery list', "What's on the grocery list?", False, r"\b(?:grocery|shopping list|add .* to the list)\b"),
    ('chores', 'chores', 'What chores are left today?', True, r"\b(?:chore|chores|to-?do|todo)\b"),
    ('workout', 'a workout', "What's my workout today?", False, r"\b(?:workout|work out|exercise|treadmill|run|lift)\b"),
    ('dinner', 'dinner plans', "What's for dinner?", True, r"\b(?:dinner|supper|what should we eat|recipe)\b"),
]
_COMPILED = [(k, label, ask, kids, re.compile(p, re.I)) for k, label, ask, kids, p in TOPICS]
BY_KEY = {k: (label, ask, kids) for k, label, ask, kids, _ in _COMPILED}


def topic_of(text: str) -> str | None:
    for key, _label, _ask, _kids, pattern in _COMPILED:
        if pattern.search(text or ''):
            return key
    return None


def _part(minute: int) -> str:
    return 'mornings' if minute < 12 * 60 else 'afternoons' if minute < 17 * 60 else 'evenings' if minute < 21 * 60 else 'nights'


def _clock(minute: int) -> str:
    h, m = divmod(int(minute), 60)
    m = (m // 15) * 15
    return f"{(h % 12) or 12}:{m:02d}" if m else f"{(h % 12) or 12} o'clock"


def find(member: str, zone, now: datetime | None = None) -> list[dict]:
    """The routines in what this person asked over the last six weeks."""
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=WINDOW_DAYS)).replace(tzinfo=None)
    rows = (db.session.query(MavaeTurn.text, MavaeTurn.created_at, MavaeTurn.speaker, MavaeConversation.member_name)
            .join(MavaeConversation, MavaeConversation.id == MavaeTurn.conversation_id)
            .filter(MavaeTurn.role == 'user', MavaeTurn.created_at >= since)
            .filter(db.or_(MavaeTurn.speaker == member, db.and_(MavaeConversation.member_name == member,
                                                                 db.or_(MavaeTurn.speaker == '', MavaeTurn.speaker.is_(None)))))
            .all())
    times: dict[tuple, list] = defaultdict(list)
    for text, at, _speaker, _owner in rows:
        topic = topic_of(text)
        if not topic or at is None:
            continue
        local = at.replace(tzinfo=timezone.utc).astimezone(zone)
        minute = local.hour * 60 + local.minute
        days = 'weekends' if local.weekday() >= 5 else 'weekdays'
        times[(topic, days)].append((minute, local.date()))
        times[(topic, 'every day')].append((minute, local.date()))
    found = {}
    for (topic, days), seen in times.items():
        left = sorted(seen)
        while left:
            # The busiest stretch of about an hour and a half: around the same time of day, on different days.
            best = max(((m, [x for x in left if abs(x[0] - m) <= NEAR_MINUTES]) for m, _ in left),
                       key=lambda c: len({d for _, d in c[1]}))
            window = best[1]
            day_count = len({d for _, d in window})
            if day_count < MIN_DAYS:
                break
            minutes = sorted(m for m, _ in window)
            minute = minutes[len(minutes) // 2]
            possible = WINDOW_DAYS * (5 / 7 if days == 'weekdays' else 2 / 7 if days == 'weekends' else 1)
            habit = {'topic': topic, 'days': days, 'minute': minute, 'seen_days': day_count,
                     'confidence': round(min(1.0, day_count / max(1.0, possible / 2)), 2)}
            key = next((k for k in found if k[0] == topic and abs(k[1] - minute) <= 2 * NEAR_MINUTES), (topic, minute))
            held = found.get(key)
            # "every day" only when it really happens on both weekdays and weekends; otherwise the specific one.
            if held is None or (days != 'every day' and held['days'] == 'every day' and day_count * 2 > held['seen_days']) \
                    or day_count > held['seen_days'] + 1:
                found[key] = habit
            left = [x for x in left if x not in window]
    return sorted(found.values(), key=lambda h: h['minute'])


def refresh(member: str, zone, now: datetime | None = None) -> list[MavaeHabit]:
    """Bring the saved routines up to date. Forgotten ones stay forgotten."""
    saved = MavaeHabit.query.filter_by(member_name=member).all()
    for found in find(member, zone, now):
        # The same routine if it's the same thing on the same days at about the same time (times drift a little).
        row = next((h for h in saved if h.topic == found['topic'] and h.days == found['days']
                    and abs((h.minute or 0) - found['minute']) <= 2 * NEAR_MINUTES), None)
        if row is None:
            row = MavaeHabit(member_name=member, topic=found['topic'], days=found['days'], forgotten=False)
            db.session.add(row)
            saved.append(row)
        if row.forgotten:
            continue
        row.minute, row.seen_days, row.confidence = found['minute'], found['seen_days'], found['confidence']
    db.session.commit()
    return [h for h in saved if not h.forgotten]


def describe(h: MavaeHabit) -> dict:
    label, ask, _kids = BY_KEY.get(h.topic, (h.topic, '', False))
    return {'id': h.id, 'topic': h.topic, 'what': label, 'days': h.days, 'time': _clock(h.minute), 'ask': ask,
            'text': f"You often ask me about {label} around {_clock(h.minute)} on {h.days.replace('every day', 'most days')}.",
            'seen_days': h.seen_days, 'confidence': h.confidence}


def offer(member: str, zone, is_child: bool = False, now: datetime | None = None) -> dict | None:
    """The routine to offer right now, if there is one: near its usual time, not offered yet today."""
    now_local = (now or datetime.now(timezone.utc)).astimezone(zone)
    minute = now_local.hour * 60 + now_local.minute
    weekend = now_local.weekday() >= 5
    today = now_local.date().isoformat()
    for h in sorted(refresh(member, zone, now), key=lambda h: -h.confidence):
        label, ask, kids_ok = BY_KEY.get(h.topic, ('', '', False))
        if not ask or (is_child and not kids_ok) or h.last_offered == today:
            continue
        if h.days == 'weekdays' and weekend or h.days == 'weekends' and not weekend:
            continue
        if abs(h.minute - minute) > NEAR_MINUTES:
            continue
        h.last_offered = today
        db.session.commit()
        return {'id': h.id, 'ask': ask,
                'text': f"It's about {_clock(minute)}. Want {label}, like most {_part(h.minute)}?"}
    return None


def forget(member: str, habit_id: int | None = None) -> int:
    """Make her forget one routine (or all of them). She won't learn a forgotten one again."""
    rows = MavaeHabit.query.filter_by(member_name=member, forgotten=False)
    if habit_id is not None:
        rows = rows.filter_by(id=habit_id)
    count = 0
    for row in rows.all():
        row.forgotten = True
        count += 1
    db.session.commit()
    return count
