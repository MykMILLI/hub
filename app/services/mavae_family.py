"""Mavae and the family: goodnights, praise and getting to know each person.

She's the family's assistant, so each person should have their own
relationship with her. With the kids she's warm, simple and proud of them:
at bedtime she remembers the gold stars they earned today and what for
("Great job helping with dinner today, Avery!"). She knows little things
about each person from Home Hub (favorite color, favorite song, birthday) and
talks to kids differently than to grown-ups.
"""
from __future__ import annotations

import random
import re
from datetime import date, datetime, time, timezone

from flask import current_app

_GOODNIGHT = re.compile(
    r"\b(?:good ?night|g'?night|nite nite|night[ -]?night|nighty[ -]?night|sweet dreams|(?:going|off|headed|heading) to (?:bed|sleep)"
    r"|time for bed|bed ?time for (?:me|us|the (?:kids|girls)))\b|^night[.! ]*$",
    re.I,
)
_STARS_Q = re.compile(r"\b(?:how many (?:gold )?stars|how did i do today|did i (?:get|earn) (?:a |any )?(?:gold )?stars?|my stars)\b", re.I)
_FAVORITE_Q = re.compile(r"\bwhat(?:'s| is) my fav(?:ou?rite)? (color|colour|song)\b", re.I)
_GROUP = re.compile(r"\b(?:kids|girls|boys|children|both|the two of (?:you|them)|everyone)\b", re.I)


def _rng():
    return current_app.config.get('MAVAE_RANDOM') or random


def _pick(*options: str) -> str:
    return _rng().choice(options)


def _first(name: str) -> str:
    return (name or '').split(' ')[0]


def _join(names: list[str]) -> str:
    names = [n for n in names if n]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + f' and {names[-1]}' if names else ''


def kids_word() -> str:
    cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
    mavae = cfg.get('mavae') if isinstance(cfg.get('mavae'), dict) else {}
    word = str(mavae.get('kids_word') or 'girls').strip().lower()
    return word if re.fullmatch(r'[a-z ]{2,20}', word) else 'kids'


def _member(name: str):
    from ..models import FamilyMember
    return FamilyMember.query.filter_by(name=name).first()


def _local_midnight_utc() -> datetime:
    from .mavae_home_facts import _now
    now = _now()
    start = datetime.combine(now.date(), time(0, 0), tzinfo=now.tzinfo)
    return start.astimezone(timezone.utc).replace(tzinfo=None)


def stars_today(kid: str) -> list[str]:
    """Notes of the gold stars a kid was given today ('' when no note)."""
    from ..models import GoldStarAward
    rows = (GoldStarAward.query
            .filter(GoldStarAward.child_name == kid, GoldStarAward.voided_at.is_(None),
                    GoldStarAward.awarded_at >= _local_midnight_utc())
            .order_by(GoldStarAward.awarded_at).all())
    return [(r.note or '').strip().rstrip('.!') for r in rows]


def _clean_note(note: str) -> str:
    note = re.sub(r'^(?:for|because(?: of)?)\s+', '', note.strip(), flags=re.I)
    return note[:1].lower() + note[1:] if note[1:2].islower() or len(note) < 2 else note


def _praise(kid: str, notes: list[str], speaking_to_kid: bool) -> str:
    """One kid's star news, said to them or about them."""
    first = _first(kid)
    real = [_clean_note(n) for n in notes if n]
    count = len(notes)
    if not count:
        return ''
    stars = 'a gold star' if count == 1 else f'{count} gold stars'
    if real:
        what = _join(list(dict.fromkeys(real))[:2])
        if not re.match(r'^[a-z]+ing\b', what):
            # "kindness", "a clean room": praise the star, not "great job kindness".
            if speaking_to_kid:
                return _pick(f'Your star for {what} today made me smile, {first}!',
                             f'{stars[:1].upper() + stars[1:]} today for {what}. Way to go, {first}!',
                             f"I'm so proud of you, {first}. {stars[:1].upper() + stars[1:]} for {what}!")
            return f'{first} earned {stars} today for {what}.'
        if speaking_to_kid:
            return _pick(f'Great job {what} today, {first}!',
                         f'You did such a great job {what} today, {first}.',
                         f"I'm so proud of you for {what} today, {first}!",
                         f'{stars[:1].upper() + stars[1:]} today for {what}. Way to go, {first}!')
        return _pick(f'{first} earned {stars} today for {what}.', f'{first} did a great job {what} today.')
    if speaking_to_kid:
        return _pick(f'You earned {stars} today, {first}. Way to go!', f'{stars[:1].upper() + stars[1:]} today, {first}! I saw that!')
    return f'{first} earned {stars} today.'


_KID_NIGHT = (
    'Sweet dreams, {n}!',
    'Goodnight, {n}. Sleep tight and dream something wonderful.',
    'Nighty night, {n}! See you in the morning.',
    'Sleep well, {n}. I’ll be right here tomorrow.',
    'Goodnight, {n}! Dream big dreams.',
    'Time to rest those eyes, {n}. Goodnight!',
    'Goodnight, {n}. Tomorrow’s a brand new day for gold stars.',
    'Sleep tight, {n}! Don’t let the bedbugs bite.',
    'Goodnight, superstar. Sleep well, {n}!',
    'Sweet dreams, {n}. I can’t wait to hear about your dreams tomorrow!',
    'Nite nite, {n}. You did great today.',
    'Goodnight, {n}! Snuggle in and get some good rest.',
)
_GROUP_NIGHT = (
    'Goodnight, {g}! Sleep tight, you two.',
    'Sweet dreams, {g}. See you in the morning!',
    'Nighty night, {g}! Dream something wonderful.',
    'Goodnight, {g}. Get some good rest so you’re ready for tomorrow.',
    'Sleep well, {g}! I’ll be right here when you wake up.',
    'Goodnight, my favorite {g}! Sweet dreams.',
)
_ADULT_NIGHT = (
    'Goodnight, {n}. Get some good rest.',
    'Sleep well, {n}. You earned it today.',
    'Goodnight, {n}! I’ll keep an eye on things.',
    'Rest up, {n}. See you tomorrow.',
)
_COLOR_DREAM = ('Dream in {c}!', 'I hope your dreams are {c} tonight.')


def _kid_goodnight(kid: str) -> str:
    notes = stars_today(kid)
    praise = _praise(kid, notes, True)
    night = _pick(*_KID_NIGHT).format(n=_first(kid))
    row = _member(kid)
    color = (getattr(row, 'favorite_color', '') or '').strip().lower()
    extra = f" {_pick(*_COLOR_DREAM).format(c=color)}" if color and re.fullmatch(r'[a-z ]{3,20}', color) and _rng().random() < 0.35 else ''
    return f"{praise} {night}{extra}".strip() if praise else f"{night}{extra}".strip()


def _group_goodnight(kids: list[str]) -> str:
    parts = [_praise(k, stars_today(k), True) for k in kids]
    parts = [p for p in parts if p]
    night = _pick(*_GROUP_NIGHT).format(g=kids_word())
    if not parts:
        return _pick(night, f'{night} Tomorrow’s a brand new day for gold stars.')
    return f"{' '.join(parts)} {night}"


def _adult_goodnight(actor: str) -> str:
    from . import gold_stars as gs
    night = _pick(*_ADULT_NIGHT).format(n=_first(actor))
    try:
        news = [_praise(k, stars_today(k), False) for k in gs.children()] if gs.can_give_stars(actor) else []
    except Exception:
        news = []
    news = [n for n in news if n]
    return f"{' '.join(news)} {night}" if news else night


def _kids_named(message: str) -> list[str]:
    from . import gold_stars as gs
    kids = gs.children()
    lowered = message.lower()
    named = [k for k in kids if re.search(rf'(?<![a-z]){re.escape(_first(k).lower())}(?![a-z])', lowered)]
    if not named and _GROUP.search(message) and not re.search(r'\bfor (?:me|us)\b', lowered):
        named = list(kids)
    return named


def _goodnight(message: str, actor: str) -> str | None:
    from . import gold_stars as gs
    from .mavae_actions import _reply
    if not _GOODNIGHT.search(message):
        return None
    me_kid = gs.resolve_child(actor)
    named = _kids_named(message)
    if me_kid and not named:
        named = [me_kid]
    if len(named) > 1:
        return _reply(_group_goodnight(named))
    if named:
        return _reply(_kid_goodnight(named[0]))
    return _reply(_adult_goodnight(actor))


def _stars_answer(message: str, actor: str):
    from . import gold_stars as gs
    from .mavae_actions import _reply
    if not _STARS_Q.search(message):
        return None
    kid = gs.resolve_child(actor)
    if not kid:
        named = _kids_named(message)
        if not named or not gs.can_give_stars(actor):
            return None
        lines = []
        for k in named:
            b = gs.balances(k)
            today = _praise(k, stars_today(k), False) or f'{_first(k)} has no new stars yet today.'
            lines.append(f"{today} {_first(k)} has {b['available']} to spend" + (f" and {b['waiting']} waiting to stick on the chart." if b['waiting'] else '.'))
        return _reply(' '.join(lines))
    b = gs.balances(kid)
    today = _praise(kid, stars_today(kid), True)
    waiting = f" You have {b['waiting']} waiting. Go stick {'it' if b['waiting'] == 1 else 'them'} on your chart!" if b['waiting'] else ''
    if today:
        return _reply(f"{today} You have {b['available']} stars to spend.{waiting}")
    return _reply(_pick(f"No new stars yet today, {_first(kid)}, but there's still time! You have {b['available']} stars to spend.{waiting}",
                        f"You have {b['available']} stars to spend, {_first(kid)}.{waiting} Let's see if we can earn another one today!"))


def _favorite_answer(message: str, actor: str):
    from .mavae_actions import _reply
    m = _FAVORITE_Q.search(message)
    if not m:
        return None
    row = _member(actor)
    field = 'favorite_song' if m.group(1).lower() == 'song' else 'favorite_color'
    value = (getattr(row, field, '') or '').strip()
    what = 'song' if field == 'favorite_song' else 'color'
    if value:
        return _reply(_pick(f"Your favorite {what} is {value}! Did I get it right?", f"It's {value}, of course!"))
    return _reply(f"Hmm, you haven't told me your favorite {what} yet, {_first(actor)}. What is it? "
                  f"A grown-up can add it to your profile in Settings, or just say \"remember that my favorite {what} is …\".")


def handle(message: str, actor: str) -> dict | None:
    for fn in (_goodnight, _stars_answer, _favorite_answer):
        reply = fn(message, actor)
        if reply:
            return reply
    return None


def about(actor: str) -> dict:
    """Who Mavae is talking to, so she can talk the right way."""
    from . import gold_stars as gs
    from ..permissions import is_extended_member
    row = _member(actor)
    kind = 'child' if gs.resolve_child(actor) else 'extended family' if is_extended_member(actor) else 'adult'
    facts = []
    if row is not None:
        if (row.favorite_color or '').strip():
            facts.append(f"favorite color {row.favorite_color.strip()}")
        if (row.favorite_song or '').strip():
            facts.append(f"favorite song {row.favorite_song.strip()}")
        if row.birthday:
            today = date.today()
            facts.append(f"birthday {row.birthday.strftime('%B')} {row.birthday.day}"
                         + (' (today!)' if (row.birthday.month, row.birthday.day) == (today.month, today.day) else ''))
    return {'name': actor, 'kind': kind, 'facts': facts[:4]}
