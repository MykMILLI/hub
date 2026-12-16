"""A personal trainer's program, continued in Home Hub (Rachel's to start with).

It works the way her trainer's did: the same exercises for a month-long block, 3 sets each,
reps that start high and drop week by week (12, 10, 8, 6-8) while the weights go up, then new
variations next block. Coach Mavae fills in the weights from what was logged and may swap a move
only for one of the same family that fits the person's rules (for Rachel: nothing that loads the
spine, no at-home leg extensions). Everything here is plain rules, no model, so it can't drift.

A program is JSON (FitnessPlan.body_json, kind 'training', with "style": "trainer"):
{
  "style": "trainer", "sets": 3, "reps_by_week": ["12", "10", "8", "6-8"],
  "warmup": "10 min treadmill walk", "cooldown": "Back stretches",
  "cardio": {"days": ["Wed", "Fri", "Sun"], "minutes": 30, "hr_low": 120, "hr_high": 130},
  "steps": 10000, "weigh_in": "Mon",
  "rules": {"avoid": ["At Home Leg Extension"], "no_spine_loading": true},
  "blocks": [{"name": "December", "starts": "2026-12-07", "weeks": 4, "split": "Body-part split",
              "days": [{"day": "Mon", "title": "Day 1 Back/Delts/Chest/Biceps",
                        "exercises": [{"label": "A", "name": "Banded Lat Pull Down"}, ...]}]}],
  "swaps": {"At Home Leg Extension": "Leg Extension (machine)"}      # standing swaps ("for good")
}

Optional, for programs that need more (Mykal's athletic return, Dec 2026); Rachel's plan uses none of it:
  "families": {...}              the person's own exercise library (merged over Rachel's), for swaps and weight steps
  "equipment": {"dumbbell_min": 25, "dumbbell_max": 50}   what their dumbbells can do
  "lower_families": ["m_squat"]  their own families that are lower body (barbell steps of 10 lb)
  "daily": [{"key": "dog_walk", "label": "Walk the dog", "detail": "15-20 min"}]   a checkbox on every day
  "meals": {...}                 the meal plan shown on the Plan page's Meals tab
  block: "light_weeks": [4]      a lighter week (one set fewer, same weights)
  day:   "warmup", "cooldown", "about", "treadmill_by_week": ["mile", "12330", "ladder20"] (library ids;
         the last one repeats), "focus"
  exercise: "sets": 3 or [2, 3, 3, 3] by week, "reps": "12" or ["12", "12", "10", "10"] by week, "weeks": [3, 4]
            (only those weeks of the block), "load": dumbbell | barbell | band | body | machine | time,
            "hint": "start ~35 lb", "cues": ["knees out"], "tempo": "3-1-1", "rest_s": 60
"""
from __future__ import annotations

import re
from datetime import date, timedelta

DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

# Rachel's exercise library, by family. A swap stays inside a family; a new block may only use these.
FAMILIES: dict[str, list[str]] = {
    'quad': ['Leg Extension (machine)', 'Bulgarian Split Squat', 'Goblet Squat, heels elevated', 'Stationary Lunges', 'Step Ups, dumbbells'],
    'squat': ['Squats, dumbbells', 'Goblet Squat, heels elevated', 'Bulgarian Split Squat', 'Stationary Lunges', 'Walking lunges', 'Step Ups, dumbbells'],
    'hinge': ['Romanian Deadlift', 'RDL, B stance, with rotation', 'Straight Leg Deadlift, dumbbells', 'Single Leg RDL, dumbbells', 'Stability Ball Glute Extension'],
    'glute': ['Hip thrusts, weighted', 'Stability Ball Froggies', 'Standing Banded Glute Kickbacks', 'Banded Abductors, upright', 'Glute Bridge, weighted'],
    'hamstring': ['Stability Ball Hamstring Curl', 'Leg Curl (machine)'],
    'calf': ['Single Leg Calf Raise Holding Dumbbells', 'Standing Calf Raise, dumbbells'],
    'vertical_pull': ['Banded Lat Pull Down', 'Neutral Grip Banded Lat Pulldown', 'Underhand lat pull down with band'],
    'row': ['45 Degree Row', 'Single arm row', 'Banded Motorcycle Rows', 'Neutral Grip Banded Row'],
    'chest': ['Flat Dumbbell Bench Press', 'Incline Bench Press on Stability Ball', 'Stability Ball Chest Press', 'Incline Dumbbell Press'],
    'fly': ['Dumbbell Flies', 'Incline Dumbbell Flies'],
    'shoulder_press': ['Overhead press, seated', 'Overhead Press, standing', 'Bradford press', 'Arnold Press, seated'],
    'delts': ['Lateral Raises', 'Leaning lateral raises', 'Single Arm Lateral Raises', 'Front to Side Lateral Raises', 'Y Raises, dumbbells', 'Front Raises, seated', 'Upright Row, dumbbells'],
    'rear_delts': ['Banded Face Pull', 'Rear Delt Flies, dumbbells'],
    'biceps': ['High Anchor Banded Curls', 'Low Anchor Banded Curls, Facing Away', 'Banded Curls', 'Preacher Curl, Stability Ball', 'Wide/narrow Bicep Curl Combo, dumbbells', 'Hammer Curls, dumbbells'],
    'triceps': ['Banded Tricep Pushdown', 'Banded Tricep Extension', 'PJR Pullovers', 'Bench Dips', 'Overhead Tricep Extension, dumbbell'],
}
LOWER = {'quad', 'squat', 'hinge', 'glute', 'hamstring', 'calf'}
SMALL = {'delts', 'rear_delts', 'fly', 'biceps', 'triceps', 'calf'}     # isolation moves: smaller weight steps

# Lifts that load the spine: never added unless the person's doctor or physio has said yes.
SPINE_LOADING = re.compile(r'\b(barbell (back )?squat|back squat|conventional deadlift|good ?morning|barbell deadlift|sumo deadlift)\b', re.I)


def families(program: dict | None = None) -> dict[str, list[str]]:
    """Rachel's library, with the person's own families (program["families"]) added or replacing."""
    extra = (program or {}).get('families') or {}
    return {**FAMILIES, **{k: list(v) for k, v in extra.items() if isinstance(v, list)}} if extra else FAMILIES


def family_of(name: str, program: dict | None = None) -> str | None:
    key = (name or '').strip().lower()
    for fam, moves in families(program).items():
        if any(m.lower() == key for m in moves):
            return fam
    return None


def load_of(name: str, ex: dict | None = None) -> str:
    if ex and ex.get('load'):
        return str(ex['load'])
    n = (name or '').lower()
    if 'barbell' in n or 'trap bar' in n:
        return 'barbell'
    if 'band' in n:
        return 'band'
    if 'machine' in n:
        return 'machine'
    if 'stability ball' in n and 'press' not in n and 'curl, stability' not in n or n in ('bench dips', 'stability ball froggies'):
        return 'body'
    if 'lunges' in n and 'dumbbell' not in n:
        return 'body'
    return 'dumbbell'


# ---------------------------------------------------------------- calendar
def block_for(program: dict, day: date) -> tuple[dict | None, int]:
    """The block running on `day` and its week (1-based), or (None, 0)."""
    best = None
    for b in program.get('blocks') or []:
        try:
            start = date.fromisoformat(b['starts'])
        except (KeyError, ValueError):
            continue
        if start <= day:
            best = (b, start)
    if not best:
        return None, 0
    b, start = best
    return b, (day - start).days // 7 + 1


def reps_for_week(program: dict, week: int) -> str:
    """12 → 10 → 8 → 6-8, and a lighter week (back to 12, same weights) when a block runs past its 4th."""
    scheme = program.get('reps_by_week') or ['12', '10', '8', '6-8']
    if week <= 0:
        return scheme[0]
    if week > len(scheme):
        return 'light'
    return str(scheme[week - 1])


def target_low(reps: str) -> int:
    nums = [int(x) for x in re.findall(r'\d+', reps or '')]
    return min(nums) if nums else 12


def target_high(reps: str) -> int:
    nums = [int(x) for x in re.findall(r'\d+', reps or '')]
    return max(nums) if nums else 12


def standing_name(program: dict, name: str) -> str:
    """A move after the person's standing ("for good") swaps."""
    seen = 0
    swaps = program.get('swaps') or {}
    while name in swaps and seen < 5:
        name, seen = swaps[name], seen + 1
    return name


def _by_week(value, week: int, default):
    """A value that may change week by week: a list (last one repeats) or one value."""
    if isinstance(value, list):
        return value[min(max(week, 1), len(value)) - 1] if value else default
    return default if value in (None, '') else value


def _exercise(program: dict, e: dict, week: int, light: bool) -> dict | None:
    weeks = e.get('weeks')
    if isinstance(weeks, list) and weeks and week not in weeks:
        return None
    name = standing_name(program, e.get('name', ''))
    out = {'label': e.get('label', ''), 'name': name, 'was': e.get('name', '') if name != e.get('name', '') else ''}
    if 'sets' in e or 'reps' in e:                       # this move has its own prescription
        sets = int(_by_week(e.get('sets'), week, program.get('sets') or 3) or 1)
        out['sets'] = max(1, sets - 1) if light and sets > 1 else sets
        out['reps'] = str(_by_week(e.get('reps'), week, ''))
    for k in ('load', 'hint', 'tempo', 'rest_s', 'note'):
        if e.get(k) not in (None, ''):
            out[k] = e[k]
    if e.get('cues'):
        out['cues'] = [str(c) for c in e['cues']][:4]
    return out


def day_plan(program: dict, day: date) -> dict:
    """What `day` holds: a workout, a cardio walk, or rest; plus the Monday weigh-in and the daily checks."""
    b, week = block_for(program, day)
    dow = DOW[day.weekday()]
    out = {'date': day.isoformat(), 'dow': dow, 'kind': 'rest', 'title': 'Rest day',
           'weigh_in': bool(program.get('weigh_in', 'Mon')) and dow == (program.get('weigh_in') or 'Mon')}
    if program.get('daily'):
        out['daily'] = [{'key': str(d.get('key')), 'label': str(d.get('label') or d.get('key')), 'detail': str(d.get('detail') or '')}
                        for d in program['daily'] if d.get('key')]
    if not b:
        return out
    out.update(block=b.get('name', ''), week=week, weeks=int(b.get('weeks') or 4))
    if b.get('phase'):
        out['phase'] = b['phase']
    workout = next((d for d in b.get('days') or [] if str(d.get('day', ''))[:3].title() == dow), None)
    cardio = program.get('cardio') or {}
    if workout:
        reps = reps_for_week(program, week)
        light = reps == 'light' or week in (b.get('light_weeks') or [])
        moves = [m for m in (_exercise(program, e, week, light) for e in workout.get('exercises') or []) if m]
        out.update(kind='strength', title=workout.get('title') or 'Workout', reps='12' if reps == 'light' else reps, light=light,
                   sets=int(program.get('sets') or 3), warmup=workout.get('warmup') or program.get('warmup') or '',
                   cooldown=workout.get('cooldown') or program.get('cooldown') or '', exercises=moves)
        if workout.get('about'):
            out['about'] = workout['about']
        if workout.get('focus'):
            out['focus'] = workout['focus']
        tm = _by_week(workout.get('treadmill_by_week'), week, None)
        if tm:
            out['treadmill'] = str(tm)
    elif dow in (cardio.get('days') or []):
        out.update(kind='cardio', title=f"Steady walk · {int(cardio.get('minutes') or 30)} min",
                   minutes=int(cardio.get('minutes') or 30), hr_low=cardio.get('hr_low'), hr_high=cardio.get('hr_high'))
    return out


# ---------------------------------------------------------------- weights
def _step(name: str, imperial: bool = True, program: dict | None = None, load: str = '') -> float:
    fam = family_of(name, program)
    if load == 'barbell':
        return 10.0 if fam in LOWER or fam in ((program or {}).get('lower_families') or []) else 5.0
    if load == 'dumbbell' and (program or {}).get('equipment', {}).get('dumbbell_step'):
        return float(program['equipment']['dumbbell_step'])
    return (2.5 if fam in SMALL else 5.0) if imperial else (1.0 if fam in SMALL else 2.0)


def default_weight(program: dict, name: str, ex: dict | None = None) -> float | None:
    """Starting point with no history: about 25 lb lower body, 15 lb upper (10 for small moves)."""
    named = (program.get('start_weights') or {}).get(name)
    if isinstance(named, (int, float)):
        return float(named)
    if load_of(name, ex) != 'dumbbell':
        return None
    start = program.get('start_weights') or {'lower': 25, 'upper': 15, 'small': 10}
    fam = family_of(name, program)
    if fam in LOWER and fam != 'calf':
        return float(start.get('lower', 25))
    if fam in SMALL:
        return float(start.get('small', 10))
    return float(start.get('upper', 15))


def suggest(program: dict, name: str, reps: str, last: dict | None, max_weight: float | None = None, ex: dict | None = None) -> dict:
    """This session's weight for a move, from the last time it was done.

    last: {'reps': '12', 'sets': [{'weight': 15, 'reps': 12}, ...]} or None.
    Hit every set at the target → a step heavier (the reps drop each week, so the weight climbs).
    Missed reps → the same weight again. Missed badly (3+ short on most sets) → a step lighter.
    """
    load = load_of(name, ex)
    eq = program.get('equipment') or {}
    if max_weight is None:
        max_weight = float(eq.get('dumbbell_max') or 55)
    min_weight = float(eq.get('dumbbell_min') or 0) if load == 'dumbbell' else 0.0
    if load == 'time':
        return {'weight': None, 'unit': 'time', 'why': 'Log the seconds you held. Add 5–10 seconds when it feels solid.'}
    if load == 'band':
        tip = 'Same band. When every set feels easy, use the next band.'
        if last and last.get('sets') and all(int(s.get('reps') or 0) >= target_low(last.get('reps', '')) for s in last['sets']):
            tip = 'You hit every set last time: try the next band, or slow the lowering to 3 seconds.'
        return {'weight': None, 'unit': 'band', 'why': tip}
    if load == 'body':
        return {'weight': None, 'unit': 'body', 'why': 'Bodyweight: control every rep, pause at the top.'}
    sets = (last or {}).get('sets') or []
    weights = [float(s['weight']) for s in sets if s.get('weight')]
    if load in ('machine', 'barbell'):
        max_weight = 999
        if not weights and default_weight(program, name, ex) is None:
            return {'weight': None, 'unit': 'lb', 'why': 'Pick a weight where the last 2 reps are hard but doable; I’ll take it from there.'}
    if not weights:
        w = max(min_weight, default_weight(program, name, ex) or 15.0)
        return {'weight': w, 'unit': 'lb', 'why': 'Starting weight. Adjust it if the last 2 reps aren’t hard but doable.'}
    w = max(weights)
    goal = target_low(last.get('reps', ''))
    step = _step(name, program=program, load=load)
    reps_done = [int(s.get('reps') or 0) for s in sets]
    if reps == 'light' or str(reps) == '12' and target_low(last.get('reps', '')) < 12:
        # A new block, or the lighter week: start again at 12 reps, a step under last block's heaviest.
        w = max(step, w - 2 * step) if reps == 'light' else max(step, w - step)
        return {'weight': min(w, max_weight), 'unit': 'lb', 'why': 'Back to 12 reps: a little lighter than last week’s heaviest.'}
    if all(r >= goal for r in reps_done):
        nw = min(w + step, max_weight)
        why = (f'You got all {goal}s last time, so {nw:g} lb.' if nw > w else
               'You’re at the heaviest dumbbell: slow the lowering to 3 seconds, or add a rep to every set.')
        return {'weight': nw, 'unit': 'lb', 'why': why}
    if sum(1 for r in reps_done if r <= goal - 3) >= max(2, len(reps_done) // 2 + 1):
        nw = max(step, min_weight, w - step)
        return {'weight': nw, 'unit': 'lb', 'why': f'Last time was a struggle, so {nw:g} lb to get every rep with good form.'}
    return {'weight': w, 'unit': 'lb', 'why': f'Stay at {w:g} lb until every set reaches the target.'}


# ---------------------------------------------------------------- rules (what Coach Mavae may do)
def allowed(program: dict, name: str) -> tuple[bool, str]:
    """Whether a move may be in this person's plan at all."""
    rules = program.get('rules') or {}
    if any(name.strip().lower() == a.strip().lower() for a in rules.get('avoid') or []):
        return False, f'{name} is off the list (it bothered you before).'
    if rules.get('no_spine_loading') and not rules.get('spine_loading_cleared') and SPINE_LOADING.search(name):
        return False, 'That loads your spine. Only with your doctor’s or physio’s OK.'
    if not family_of(name, program):
        return False, f'{name} isn’t in your exercise list.'
    return True, ''


def swap_options(program: dict, name: str) -> list[str]:
    """Moves Coach Mavae may swap in: same family, allowed by the person's rules."""
    fam = family_of(name, program)
    if not fam:
        return []
    return [m for m in families(program)[fam] if m.lower() != name.lower() and allowed(program, m)[0]]


def validate_block(program: dict, block: dict) -> list[str]:
    """Every problem with a block (one Mavae or anyone wrote) before it goes live. Empty = fine."""
    problems = []
    days = block.get('days') or []
    if len(days) != 4:
        problems.append(f'{len(days)} training days: the plan is 4.')
    seen_days = set()
    for d in days:
        name = str(d.get('day', ''))[:3].title()
        if name not in DOW or name in seen_days:
            problems.append(f'Bad or repeated day: {d.get("day")}.')
        seen_days.add(name)
        if name in ((program.get('cardio') or {}).get('days') or []):
            problems.append(f'{name} is a cardio day.')
        moves = d.get('exercises') or []
        if not 5 <= len(moves) <= 9:
            problems.append(f'{d.get("title") or name}: {len(moves)} moves (5–9 fit in 30–60 minutes).')
        fams = {family_of(standing_name(program, m.get('name', ''))) for m in moves}
        for m in moves:
            ok, why = allowed(program, standing_name(program, m.get('name', '')))
            if not ok:
                problems.append(f'{d.get("title") or name}: {why}')
        if fams & LOWER and not fams & {'glute', 'hinge'}:
            problems.append(f'{d.get("title") or name}: a lower-body day needs a glute or hinge move.')
    lower_days = sum(1 for d in days if {family_of(m.get('name', '')) for m in d.get('exercises') or []} & LOWER)
    if days and lower_days < 2:
        problems.append('Lower body needs 2 days a week.')
    try:
        date.fromisoformat(block.get('starts', ''))
    except ValueError:
        problems.append('The block needs a start date.')
    return problems


def week_days(program: dict, start: date, days: int = 7) -> list[dict]:
    return [day_plan(program, start + timedelta(days=i)) for i in range(days)]
