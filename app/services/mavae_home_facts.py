"""What Mavae knows about the house today.

She reads it from Home Hub itself (bedtime reader and who picks the book and
the movie, bath night, today's calendar, dinner, chores, memos and stars), so
she can answer like someone who lives here: "Rachel's reading tonight; Avery
picks the movie. Want me to remind Avery at 8:15?"

Only what the person asking is allowed to see is used. Extended family don't
get the kids' routines.
"""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta, timezone

from flask import current_app

DEFAULT_BEDTIME = '20:30'
_PARENT_WORDS = {'rachel': 'Mommy', 'mykal': 'Daddy'}

_BEDTIME_Q = re.compile(
    r"\b(?:bed ?time|reading tonight|reads? tonight|read tonight|who'?s reading|who is reading|whose (?:turn|night)"
    r"|(?:story|book|movie) (?:tonight|picker)|pick(?:s|ing)? (?:the )?(?:bedtime )?(?:movie|book))\b",
    re.I,
)
_YES = re.compile(r"^(?:y|ya|yes|yeah|yep|sure|ok(?:ay)?|please|do it|sounds good|go ahead|yes,? (?:please|remind)|remind)\b", re.I)
_NO = re.compile(r"^(?:no|nope|nah|not now|no thanks|never ?mind|maybe later|that'?s ok)\b", re.I)


def _zone():
    try:
        from zoneinfo import ZoneInfo
        cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
        return ZoneInfo(str(cfg.get('timezone') or 'America/New_York'))
    except Exception:
        return timezone.utc


def _now() -> datetime:
    override = current_app.config.get('MAVAE_NOW')
    return override if override else datetime.now(_zone())


def _clock(hhmm: str) -> str:
    h, m = (int(x) for x in hhmm.split(':'))
    suffix = 'AM' if h < 12 else 'PM'
    return f"{(h % 12) or 12}:{m:02d} {suffix}" if m else f"{(h % 12) or 12} {suffix}"


def _bedtime() -> str:
    cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
    raw = str(cfg.get('bedtime_time') or DEFAULT_BEDTIME).strip()
    return raw if re.fullmatch(r'\d{1,2}:\d{2}', raw) else DEFAULT_BEDTIME


def _minus(hhmm: str, minutes: int) -> str:
    h, m = (int(x) for x in hhmm.split(':'))
    total = max(0, h * 60 + m - minutes)
    return f'{total // 60:02d}:{total % 60:02d}'


def _first(name: str) -> str:
    return (name or '').split(' ')[0]


def _is_extended(actor: str) -> bool:
    from ..permissions import is_extended_member
    return is_extended_member(actor)


def _is_child(actor: str) -> bool:
    from . import gold_stars as gs
    return bool(gs.resolve_child(actor))


def _name_for(person: str, actor: str) -> str:
    """Kids hear Mommy and Daddy; everyone else hears names."""
    if _is_child(actor):
        return _PARENT_WORDS.get(person.lower(), person)
    return person


# ---------------------------------------------------------------- bedtime

def bedtime_for(on_date: date) -> dict:
    from ..blueprints.dashboard import (
        _bedtime_child_assignments_for_reader,
        _bedtime_reader_for_date,
        _get_or_create_household_routine_state,
    )
    state = _get_or_create_household_routine_state()
    reader = _bedtime_reader_for_date(state.bedtime_anchor_date or on_date, state.bedtime_anchor_reader or 'Rachel', on_date)
    picks = _bedtime_child_assignments_for_reader(reader)
    return {'reader': reader, 'book_picker': picks['book_picker'], 'movie_picker': picks['movie_picker'], 'time': _bedtime()}


def _bedtime_answer(message: str, actor: str) -> dict | None:
    from .mavae_actions import _pick, _reply
    if not _BEDTIME_Q.search(message):
        return None
    if _is_extended(actor):
        return _reply("That's one for Mykal or Rachel. I keep the kids' bedtime routine just for the household.")
    now = _now()
    tomorrow = 'tomorrow' in message.lower()
    day = now.date() + timedelta(days=1 if tomorrow else 0)
    plan = bedtime_for(day)
    reader, book, movie = plan['reader'], plan['book_picker'], plan['movie_picker']
    bedtime = plan['time']
    remind_at = _minus(bedtime, 15)
    me = actor.lower() == reader.lower()
    reader_word = _name_for(reader, actor)
    if tomorrow:
        lead = (f"Tomorrow it's your night to read, {_first(actor)}!" if me else f"Tomorrow {reader_word} is reading.")
        return _reply(f"{lead} {book} picks the book and {movie} picks the movie.")

    after_bed = now.strftime('%H:%M') > _minus(bedtime, -60)
    if after_bed:
        nxt = bedtime_for(now.date() + timedelta(days=1))
        return _reply(f"Tonight was {reader_word}'s turn to read. Tomorrow it's {_name_for(nxt['reader'], actor)}, "
                      f"with {nxt['book_picker']} picking the book and {nxt['movie_picker']} picking the movie.")

    if _is_child(actor):
        mine = 'movie' if actor.lower() == movie.lower() else 'book' if actor.lower() == book.lower() else ''
        text = (f"{reader_word} is reading tonight, and you get to pick the {mine}! " if mine else f"{reader_word} is reading tonight. ") + \
            (f"{book} picks the book." if mine == 'movie' else f"{movie} picks the movie." if mine == 'book' else f"{book} picks the book and {movie} picks the movie.")
        return _reply(text)

    lead = _pick(f"It's your night to read, {_first(actor)}!", f"You're the reader tonight, {_first(actor)}.") if me \
        else _pick(f"{reader_word} is reading tonight.", f"Tonight's {reader_word}'s night to read.")
    text = f"{lead} {book} picks the book and {movie} picks the movie. Bedtime's at {_clock(bedtime)}."
    if now.strftime('%H:%M') < remind_at:
        text += f" Want me to remind {movie} at {_clock(remind_at)} to pick the movie?"
        return _reply(text, choices=[f'Yes, remind {movie}', 'No thanks'],
                      pending={'kind': 'bedtime.remind', 'who': movie, 'reader': reader, 'date': now.date().isoformat(), 'at': remind_at})
    return _reply(text + " It's almost movie time!")


def _resolve_remind(message: str, actor: str, pending: dict) -> dict | None:
    from .mavae_actions import _pick, _reply
    text = message.strip()
    if _NO.match(text):
        return _reply(_pick('No problem!', 'Okay, no reminder then.', 'Sounds good, I’ll leave it be.'))
    if not _YES.match(text):
        return None
    who = str(pending.get('who') or '')[:64]
    reader = str(pending.get('reader') or '')[:64]
    at = str(pending.get('at') or '20:15')
    on = str(pending.get('date') or _now().date().isoformat())
    if not re.fullmatch(r'\d{2}:\d{2}', at) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', on):
        return None
    local = datetime.fromisoformat(f'{on}T{at}').replace(tzinfo=_zone())
    reminder_utc = local.astimezone(timezone.utc).strftime('%Y-%m-%dT%H:%MZ')
    bedtime = _bedtime()
    plan = {
        'kind': 'reminder.add',
        'title': f"{who}: pick tonight's bedtime movie",
        'date': on, 'start_time': at, 'end_time': bedtime,
        'reminder_at': reminder_utc,
        'for': [n for n in dict.fromkeys([who, reader]) if n],
    }
    return _reply(_pick(f"Done! I'll give {who} a nudge at {_clock(at)} to pick the movie.",
                        f"You got it. {who} gets a reminder at {_clock(at)} to choose the movie."),
                  do=plan, actions=[{'label': 'Open calendar', 'url': '/calendar', 'open': False}])


def handle(message: str, actor: str, pending: dict | None) -> dict | None:
    if isinstance(pending, dict) and pending.get('kind') == 'bedtime.remind':
        answered = _resolve_remind(message, actor, pending)
        if answered:
            return answered
    return _bedtime_answer(message, actor)


# ------------------------------------------------------------ for the AI

_WEATHER: dict = {}


def weather_fact(actor: str) -> str:
    """The house's weather as one sentence (the same location as the Weather page), so
    Mavae answers "what's the weather" from it right away instead of searching the web.
    Kept for 10 minutes; a failed lookup is not retried for 2 minutes."""
    import time
    from ..models import FamilyMember
    from .weather_service import WeatherService
    rows = FamilyMember.query.filter(FamilyMember.weather_latitude.isnot(None), FamilyMember.weather_longitude.isnot(None)).all()
    row = next((r for r in rows if r.name == actor), None) or next((r for r in rows if not _is_extended(r.name)), None)
    if row is None:
        return ''
    key = f'{float(row.weather_latitude):.2f},{float(row.weather_longitude):.2f}'
    hit = _WEATHER.get(key)
    if hit and time.time() - hit[0] < (600 if hit[1] else 120):
        return hit[1]
    data = WeatherService.fetch_weather(float(row.weather_latitude), float(row.weather_longitude), row.weather_location_name or '')
    text = ''
    if data:
        where = data.location_name or row.weather_location_name or 'home'
        text = f"Weather now in {where} (from the Weather page): {data.narrative}"
        later = data.daily_forecast[1] if len(data.daily_forecast) > 1 else None
        if later:
            text += f" Tomorrow: {later.description.lower()}, high {round(later.max_temp)}, low {round(later.min_temp)}."
    _WEATHER[key] = (time.time(), text)
    return text


def training_plan_facts(actor: str) -> list[str]:
    """The trainer's plan someone follows, with its rules, so Coach Mavae answers within it."""
    from datetime import date
    from ..blueprints.fitness_program import _body, _day, program_row
    from . import trainer_program as tp
    row = program_row(actor, seed=False)
    if not row:
        return []
    program = _body(row)
    today = _day(program, date.today())
    rules = program.get('rules') or {}
    own = any(e.get('reps') for e in today.get('exercises') or [])
    scheme = today.get('phase') if own else f"{program.get('sets', 3)} sets × {tp.reps_for_week(program, today.get('week', 0))} reps"
    bits = [f"{_first(actor)} follows a personal trainer's plan in Fitness › Plan ({today.get('block', '')} block, week {today.get('week', 0)}"
            f"{', ' + scheme if scheme else ''})."]
    if program.get('health'):
        bits.append(str(program['health']))
    if today['kind'] == 'strength':
        moves = ', '.join(f"{e['name']} {e['sets']}×{e['reps']}" if e.get('reps') else e['name'] for e in today['exercises'])
        bits.append(f"Today: {today['title']} ({moves}).")
        if today.get('treadmill'):
            bits.append(f"It includes a treadmill session from their library ({today['treadmill']}) that controls the treadmill.")
    elif today['kind'] == 'cardio':
        bits.append(f"Today: {today['title']}, heart rate {today.get('hr_low')}-{today.get('hr_high')}.")
    rule = ['only swap a move for a similar one from Fitness › Plan › Swap', 'never change calories or macros']
    if rules.get('no_spine_loading') and not rules.get('spine_loading_cleared'):
        rule.insert(0, 'never suggest spine-loading lifts (barbell back squats, deadlifts) unless their doctor or physio cleared them')
    if rules.get('avoid'):
        rule.insert(0, f"never suggest {', '.join(rules['avoid'])}")
    rules_line = 'Training rules: ' + '; '.join(rule) + '. Pain means stop and check with a doctor.'
    return [rules_line, ' '.join(bits)]


def facts_for_ai(actor: str) -> list[str]:
    """Short plain sentences about today that the AI can use to answer."""
    facts: list[str] = []
    now = _now()
    facts.append(f"It's {now.strftime('%A, %B')} {now.day}, {_clock(now.strftime('%H:%M'))}.")
    extended = _is_extended(actor)
    try:
        weather = weather_fact(actor)
        if weather:
            facts.append(weather)
    except Exception:
        current_app.logger.debug('Mavae weather fact skipped', exc_info=True)
    try:
        facts.extend(training_plan_facts(actor))
    except Exception:
        current_app.logger.debug('Mavae training plan fact skipped', exc_info=True)

    def safe(fn):
        try:
            fn()
        except Exception:
            current_app.logger.debug('Mavae fact skipped', exc_info=True)

    if not extended:
        def bedtime():
            plan = bedtime_for(now.date())
            facts.append(f"Bedtime is {_clock(plan['time'])}. {plan['reader']} reads tonight; {plan['book_picker']} picks the book and "
                         f"{plan['movie_picker']} picks the movie (the parents take turns reading every other night).")
        safe(bedtime)

        def bath():
            from ..blueprints.dashboard import _build_routine_payload, _get_or_create_household_routine_state
            info = _build_routine_payload(_get_or_create_household_routine_state())['bath']
            due = info.get('next_due_date') or ''
            when = 'tonight' if due <= now.date().isoformat() else f"next on {due}"
            facts.append(f"Bath night is {when}: {info['avery']}, {info['harley']}.")
        safe(bath)

    def calendar():
        from ..blueprints.family_calendar import _can_view_event, _expand_events
        from ..models import FamilyCalendarEvent
        rows = [r for r in FamilyCalendarEvent.query.all() if _can_view_event(r, actor)]
        today = _expand_events(rows, now.date(), now.date())[:6]
        if today:
            items = [f"{e['title']}" + (f" at {_clock(e['start_time'])}" if e.get('start_time') else '') for e in today]
            facts.append('On the calendar today: ' + '; '.join(items) + '.')
        else:
            facts.append('Nothing is on the family calendar today.')
    safe(calendar)

    def dinner():
        from ..models import MealPlanEntry
        rows = MealPlanEntry.query.filter_by(date=now.date()).all()
        meals = [m.title for m in rows if (m.meal_type or '') == 'dinner' and (m.visibility or 'family') == 'family' and not extended]
        if meals:
            facts.append('Dinner tonight: ' + ', '.join(meals[:2]) + '.')
    safe(dinner)

    def chores():
        from ..models import Chore
        mine = []
        for c in Chore.query.filter(Chore.done.is_(False)).order_by(Chore.id.desc()).limit(200).all():
            try:
                names = json.loads(c.assignees_json or '[]') or ([c.assignee] if c.assignee else [])
            except Exception:
                names = []
            if actor in names and (c.due_date is None or c.due_date <= now.date()):
                mine.append(c.description[:60])
        if mine:
            facts.append(f"{_first(actor)}'s open chores and to-dos: " + '; '.join(mine[:4]) + (f' (and {len(mine) - 4} more)' if len(mine) > 4 else '') + '.')
    safe(chores)

    def memos():
        from ..blueprints.home_screen import _visible_memos
        rows = _visible_memos(actor, limit=3)
        if rows:
            facts.append('Memos on the board: ' + '; '.join(f"{m['creator']}: {m['text'][:80]}" for m in rows) + '.')
    safe(memos)

    if not extended:
        def stars():
            from . import gold_stars as gs
            if not gs.can_give_stars(actor) and not _is_child(actor):
                return
            parts = []
            for kid in gs.children():
                if _is_child(actor) and kid.lower() != actor.lower():
                    continue
                b = gs.balances(kid)
                parts.append(f"{kid} has {b['available']} gold stars" + (f" and {b['waiting']} waiting to stick on the chart" if b['waiting'] else ''))
            if parts:
                facts.append('Gold stars: ' + '; '.join(parts) + '.')
        safe(stars)
    return facts[:10]
