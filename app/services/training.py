"""Coach Mavae's training brain: the rules a good personal trainer follows, as plain code.

- The program is a periodized plan (NASM OPT-style phases with a deload week), so every week
  has a reason, and the page can show where the program is going.
- Double progression: hit the top of the rep range at RPE 7 or easier on every set, and the
  load (or the bodyweight version) goes up next time; miss the bottom of the range or grind
  at RPE 9+, and it stays or comes down. Every change carries its "why".
- Warm-ups, cool-downs and cardio are logged in minutes, not reps × pounds.
- Heart-rate zones from max HR (Tanaka: 208 − 0.7 × age); zones 4 and 5 (80%+) are the
  "Target Zone". 12+ Target Zone minutes is the session goal on cardio days.
- Readiness from last night's sleep and resting HR against your own 4-week baseline.
- Treadmill workouts are segments (minutes, mph, incline), scaled to each person's paces.
Everything here is pure: callers pass data in, nothing touches the database.
"""
from __future__ import annotations

import math
import re
from datetime import date, timedelta

LB = 2.20462

# ---------------------------------------------------------------- phases
PHASES = {
    1: {'name': 'Phase 1 · Stabilization', 'short': 'Stabilization', 'sets': '2–3', 'reps': '12–20', 'tempo': '4-2-1', 'rest_s': 60, 'rpe': 6,
        'focus': 'Slow, controlled reps, balance and core work.',
        'why': 'Teaches your joints and core to hold good positions before the weights go up. Fewer aches later.'},
    2: {'name': 'Phase 2 · Strength endurance', 'short': 'Strength endurance', 'sets': '3', 'reps': '10–12', 'tempo': '2-0-2', 'rest_s': 60, 'rpe': 7,
        'focus': 'Supersets: a strength move straight into a stability move.',
        'why': 'More work in less time burns more and builds the base strength the next phase needs.'},
    3: {'name': 'Phase 3 · Build muscle', 'short': 'Muscle', 'sets': '3–4', 'reps': '8–12', 'tempo': '2-0-2', 'rest_s': 75, 'rpe': 8,
        'focus': 'Heavier sets, more volume per muscle.',
        'why': 'Muscle keeps your metabolism up, so the weight you lose is fat, not muscle.'},
    4: {'name': 'Phase 4 · Max strength', 'short': 'Strength', 'sets': '4–5', 'reps': '3–6', 'tempo': '1-0-1', 'rest_s': 150, 'rpe': 8,
        'focus': 'Heavy, low reps, long rests.',
        'why': 'Teaches your nervous system to use more muscle at once: everything feels lighter after.'},
    5: {'name': 'Phase 5 · Power', 'short': 'Power', 'sets': '3–5', 'reps': '5–8', 'tempo': 'fast', 'rest_s': 120, 'rpe': 8,
        'focus': 'A strength move paired with an explosive one.',
        'why': 'Turns strength into speed for your sport.'},
}
DELOAD = {'name': 'Deload · recover & retest', 'short': 'Deload', 'sets': 'half', 'reps': 'same', 'tempo': '', 'rest_s': 60, 'rpe': 5,
          'focus': 'Half the sets at the same weights, plus a 1-mile walk test.',
          'why': 'Your body gets stronger while it recovers. A planned light week, not a step back.'}


def phase_number(text: str | None) -> int:
    m = re.search(r'phase\s*(\d)', text or '', re.I)
    return int(m.group(1)) if m and 1 <= int(m.group(1)) <= 5 else 1


def program_blocks(weeks: int, start_phase: int = 1, goal: str = 'health') -> list[dict]:
    """The phases across the program: 4-week blocks with a deload week after every two blocks."""
    weeks = max(1, min(int(weeks or 4), 52))
    top = 5 if goal == 'sport' else 4 if goal in ('strength', 'build_muscle') else 3
    order = list(range(start_phase, top + 1)) or [start_phase]
    blocks, wk, i, since_deload = [], 1, 0, 0
    while wk <= weeks:
        if since_deload >= 8 and weeks - wk >= 1:
            blocks.append({'phase': 0, 'start': wk, 'end': wk, **DELOAD})
            wk += 1
            since_deload = 0
            continue
        n = order[min(i, len(order) - 1)]
        length = min(4, weeks - wk + 1)
        blocks.append({'phase': n, 'start': wk, 'end': wk + length - 1, **PHASES[n]})
        wk += length
        since_deload += length
        i += 1
    merged: list[dict] = []
    for b in blocks:                                   # back-to-back blocks of one phase are one block
        if merged and merged[-1]['phase'] == b['phase'] and b['phase']:
            merged[-1]['end'] = b['end']
        else:
            merged.append(b)
    # A long plan ends with a retest week, unless a deload week was in the last month already.
    last_deload = max((b['end'] for b in merged if not b['phase']), default=0)
    if weeks >= 8 and weeks - last_deload >= 5 and merged[-1]['phase'] and merged[-1]['end'] - merged[-1]['start'] >= 2:
        last = merged[-1]
        last['end'] -= 1
        merged.append({'phase': 0, 'start': last['end'] + 1, 'end': last['end'] + 1, **DELOAD})
    return merged


def block_for_week(blocks: list[dict], week: int) -> dict:
    for b in blocks:
        if b['start'] <= week <= b['end']:
            return b
    return blocks[-1]


# ---------------------------------------------------------------- exercises
TIMED = re.compile(r'\b(walk|walking|jog|jogging|run|running|treadmill|bike|cycle|cycling|row(?:er|ing)? machine|elliptical|stair|'
                   r'warm[- ]?up|cool[- ]?down|stretch|stretching|mobility|foam roll|plank|hold|wall sit|dead hang|jump rope|march)\b', re.I)
DURATION = re.compile(r'(\d+(?:\.\d+)?)\s*(min(?:ute)?s?|m\b|sec(?:ond)?s?|s\b)', re.I)

# pattern, cues, a bodyweight ladder (easier -> harder)
CUES = {
    'push-up': ('push', ['Hands just wider than shoulders, body in one straight line', 'Elbows about 45°, not flared out',
                         'Lower until your chest is a fist from the floor, then push the floor away']),
    'squat': ('squat', ['Feet shoulder-width, toes slightly out', 'Sit your hips back and down, chest proud',
                        'Knees track over your toes; drive up through your whole foot']),
    'lunge': ('squat', ['Long step, torso tall', 'Back knee drops straight down toward the floor', 'Push through the front heel to come up']),
    'deadlift': ('hinge', ['Push your hips back like closing a car door with your butt', 'Flat back, weights close to your legs',
                           'Stand tall by squeezing your glutes, not leaning back']),
    'glute bridge': ('hinge', ['Feet flat, close to your hips', 'Drive through your heels and squeeze your glutes at the top',
                               'Ribs down: don’t arch your low back']),
    'hip thrust': ('hinge', ['Upper back on the bench edge, chin tucked', 'Drive through your heels to a flat tabletop', 'Pause and squeeze at the top']),
    'row': ('pull', ['Flat back, brace your core', 'Pull your elbow toward your hip, not your shoulder', 'Squeeze your shoulder blade at the top, lower slowly']),
    'pull-up': ('pull', ['Start from a dead hang, shoulders pulled down', 'Drive your elbows down to your ribs', 'Chin over the bar, lower under control']),
    'press': ('push', ['Brace your core and squeeze your glutes', 'Press straight up, biceps by your ears at the top', 'Lower slowly to shoulder height']),
    'bench press': ('push', ['Shoulder blades squeezed together and down', 'Lower to mid-chest, elbows about 45°', 'Feet planted, press up and slightly back']),
    'curl': ('pull', ['Elbows pinned to your sides', 'Curl without swinging', 'Lower slowly: 3 seconds down']),
    'plank': ('core', ['Elbows under shoulders, body straight from head to heels', 'Squeeze glutes and pull belly button in', 'Breathe; don’t let your hips sag']),
    'side plank': ('core', ['Elbow under shoulder, feet stacked or staggered', 'Lift your hips into a straight line', 'Keep your top shoulder stacked']),
    'dead bug': ('core', ['Low back pressed into the floor', 'Reach opposite arm and leg slowly', 'Exhale fully as you reach']),
    'bird dog': ('core', ['Hands under shoulders, knees under hips', 'Reach opposite arm and leg long, hips level', 'Pause 2 seconds, then switch']),
    'step-up': ('squat', ['Whole foot on the step', 'Drive through the top leg, don’t push off the bottom one', 'Control the way down']),
    'face pull': ('pull', ['Pull the band to your forehead, elbows high', 'Rotate your hands back at the end', 'Squeeze between your shoulder blades']),
    'side bend': ('core', ['Stand tall, weight in one hand', 'Bend straight to the side, no twisting', 'Use your obliques to come back up']),
    'walk': ('cardio', ['Tall posture, eyes forward', 'Easy arm swing, land under your hips', 'Conversational pace: you can talk in full sentences']),
}
LADDERS = {
    'push': ['Wall push-ups', 'Incline push-ups (hands on bench)', 'Knee push-ups', 'Push-ups', 'Decline push-ups (feet on bench)'],
    'squat': ['Box squats (to a chair)', 'Bodyweight squats', 'Goblet squats'],
    'pull': ['Band rows', 'Inverted rows (under a table)', 'Negative pull-ups', 'Pull-ups'],
    'hinge': ['Glute bridges', 'Single-leg glute bridges', 'Hip thrusts'],
}


def _norm(name: str) -> str:
    return re.sub(r'\s+', ' ', re.sub(r'[^a-z0-9 -]', ' ', (name or '').lower())).strip()


def cues_for(name: str) -> tuple[str, list[str]]:
    n = _norm(name).replace('pushup', 'push-up').replace('push up', 'push-up').replace('pullup', 'pull-up').replace('pull up', 'pull-up')
    best = ''
    for key in CUES:
        if key in n and len(key) > len(best):
            best = key
    if best:
        return CUES[best][0], CUES[best][1]
    if TIMED.search(n):
        return 'cardio', CUES['walk'][1]
    return 'other', []


def ladder_step(name: str, pattern: str, step: int) -> str | None:
    """The easier (-1) or harder (+1) bodyweight version, if the move is on a ladder."""
    rungs = LADDERS.get(pattern) or []
    n = _norm(name)
    names = [_norm(r) for r in rungs]
    if n in names:
        i = names.index(n)
    else:                                   # the longest rung inside the name ("incline push-ups hands on bench")
        hits = [(len(r), k) for k, r in enumerate(names) if r.split(' hands')[0].split(' feet')[0].split(' under')[0].split(' to ')[0] in n]
        if not hits:
            return None
        i = max(hits)[1]
    j = i + step
    return rungs[j] if 0 <= j < len(rungs) else None


def rep_range(reps) -> tuple[int, int]:
    nums = [int(x) for x in re.findall(r'\d+', str(reps or ''))]
    if not nums:
        return 8, 12
    return (min(nums[0], nums[-1]), max(nums[0], nums[-1])) if len(nums) > 1 else (nums[0], nums[0])


def duration_s(text: str) -> int | None:
    m = DURATION.search(str(text or ''))
    if not m:
        return None
    v = float(m.group(1))
    return int(v * 60 if m.group(2).lower().startswith('m') else v)


def classify(ex: dict) -> dict:
    """One plan exercise -> a session block: timed (minutes) or sets (reps × load)."""
    name = str(ex.get('name') or 'Exercise')
    pattern, cues = cues_for(name)
    if ex.get('cues'):
        cues = [str(c) for c in ex['cues']][:4]                        # Coach Mavae's own cues win
    secs = duration_s(ex.get('reps')) or duration_s(name)
    timed = bool(TIMED.search(name)) and (secs is not None or pattern == 'cardio' or 'warm' in name.lower() or 'cool' in name.lower())
    if timed:
        if secs is None:
            secs = 300 if re.search(r'warm|cool', name, re.I) else 60
        holds = pattern == 'core'                                     # a plank hold keeps its sets
        return {'type': 'timed', 'name': name, 'pattern': pattern, 'cues': cues, 'seconds': secs,
                'sets': int(ex.get('sets') or 1) if holds else 1, 'rest_s': int(ex.get('rest_s') or 30),
                'note': str(ex.get('note') or ''), 'ex_id': ex.get('ex_id')}
    lo, hi = rep_range(ex.get('reps'))
    return {'type': 'sets', 'name': name, 'pattern': pattern, 'cues': cues, 'sets': int(ex.get('sets') or 3),
            'reps': str(ex.get('reps') or f'{lo}-{hi}'), 'lo': lo, 'hi': hi, 'rest_s': int(ex.get('rest_s') or 60),
            'tempo': str(ex.get('tempo') or ''), 'load': str(ex.get('load') or ''), 'note': str(ex.get('note') or ''), 'ex_id': ex.get('ex_id')}


def last_sets(history: list[dict], name: str) -> list[dict]:
    """The sets from the most recent workout that had this exercise. history: newest first,
    each {'day': date, 'sets': [{exercise, reps, weight_kg, rpe}]}."""
    n = _norm(name)
    for w in history:
        sets = [s for s in w.get('sets') or [] if _norm(s.get('exercise') or '') == n]
        if sets:
            return [dict(s, day=w.get('day')) for s in sets]
    return []


def progression(block: dict, history: list[dict], imperial: bool = True) -> dict:
    """Double progression: today's target and why it changed."""
    if block['type'] != 'sets':
        return {}
    prev = last_sets(history, block['name'])
    if not prev:
        return {'last': None, 'target_kg': None, 'change': None, 'why': 'First time: pick a weight you could lift about 3 more times than the target (RPE 7).'}
    reps = [int(s.get('reps') or 0) for s in prev]
    loads = [float(s.get('weight_kg') or 0) for s in prev]
    rpes = [int(s.get('rpe') or 0) for s in prev if s.get('rpe')]
    top = max(loads) if loads else 0
    hard = max(rpes) if rpes else None
    unit = 'lb' if imperial else 'kg'
    show = (lambda kg: f'{round(kg * LB / 2.5) * 2.5:g} {unit}') if imperial else (lambda kg: f'{round(kg * 2) / 2:g} {unit}')
    last_txt = f"{len(prev)} × {'/'.join(map(str, reps))}" + (f' @ {show(top)}' if top else '') + (f' · RPE {hard}' if hard else '')
    out = {'last': last_txt, 'last_day': prev[0]['day'].isoformat() if isinstance(prev[0].get('day'), date) else None, 'target_kg': top or None}
    all_top = reps and min(reps) >= block['hi'] and len(prev) >= max(1, block['sets'] - 1)
    easy = hard is None or hard <= 7
    if all_top and easy:
        if top:
            step = 5 / LB if imperial else 2.5
            if block['pattern'] in ('push', 'pull') and top < 20:          # light dumbbells move in smaller steps
                step = 2.5 / LB if imperial else 1
            out.update(target_kg=top + step, change='up',
                       why=f"Up to {show(top + step)}: you hit {block['hi']} reps on every set{' at RPE ' + str(hard) if hard else ''} last time.")
        else:
            harder = ladder_step(block['name'], block['pattern'], 1)
            if harder:
                out.update(change='level', next_name=harder,
                           why=f'Level up to {harder.lower()}: {block["hi"]}+ clean reps on every set means this version is too easy now.')
            else:
                out.update(change='tempo', why='Same move, slower: 3 seconds down and a 1-second pause at the bottom.')
    elif (reps and min(reps) < block['lo']) or (hard and hard >= 9):
        if top and (hard or 0) >= 9:
            out.update(target_kg=top * 0.9, change='down', why=f'Down to {show(top * 0.9)} for clean reps: last time was a grind (RPE {hard}).')
        else:
            out.update(change='same', why=f'Same weight: get all sets to {block["lo"]}+ reps before it goes up.')
    else:
        out.update(change='same', why=f"Same weight, aim for {block['hi']} reps on every set. When you get there, it goes up.")
    return out


# ---------------------------------------------------------------- heart rate
ZONES = [
    {'n': 1, 'name': 'Rest', 'lo': 0, 'hi': .60, 'color': '#64748b'},
    {'n': 2, 'name': 'Easy', 'lo': .60, 'hi': .70, 'color': '#3b82f6'},
    {'n': 3, 'name': 'Steady', 'lo': .70, 'hi': .80, 'color': '#22c55e'},
    {'n': 4, 'name': 'Push', 'lo': .80, 'hi': .90, 'color': '#f97316'},
    {'n': 5, 'name': 'Sprint', 'lo': .90, 'hi': 1.2, 'color': '#ef4444'},
]
TARGET_ZONE_GOAL_MIN = 12


def max_hr(age: int | None) -> int:
    return round(208 - 0.7 * (age or 40))


def zones_for(age: int | None) -> dict:
    top = max_hr(age)
    return {'max_hr': top, 'target_from': round(top * .8), 'goal_min': TARGET_ZONE_GOAL_MIN,
            'zones': [dict(z, bpm_lo=round(top * z['lo']), bpm_hi=round(top * min(z['hi'], 1))) for z in ZONES]}


def readiness(sleep_min: int | None, resting_hr: int | None, baseline_rhr: float | None) -> dict:
    """0–100 and what to do with it."""
    score, why = 85, []
    if sleep_min:
        score -= max(0, (420 - sleep_min)) / 6
        why.append(f"sleep {sleep_min // 60} h {sleep_min % 60} m")
    if resting_hr and baseline_rhr:
        diff = resting_hr - baseline_rhr
        score -= max(0, diff) * 4
        score += min(0, diff) * -1
        why.append(f'resting HR {resting_hr} ({round(diff):+d} vs your normal)')
    score = int(max(20, min(100, score)))
    if score >= 75:
        call, plan = 'go', 'Full session as written.'
    elif score >= 55:
        call, plan = 'easy', 'Lighter today: one less set on each move and stop at RPE 6.'
    else:
        call, plan = 'recover', 'Recovery day: an easy 20-minute walk and stretching. We push tomorrow.'
    return {'score': score, 'call': call, 'plan': plan, 'why': ', '.join(why)}


# ---------------------------------------------------------------- goal line
def trend(points: list[tuple[date, float]], days: int = 42) -> float | None:
    """Least-squares slope (units per day) over the last `days`."""
    if not points:
        return None
    end = points[-1][0]
    pts = [(d, v) for d, v in points if (end - d).days <= days]
    if len(pts) < 3 or (pts[-1][0] - pts[0][0]).days < 7:
        return None
    xs = [(d - pts[0][0]).days for d, _ in pts]
    ys = [v for _, v in pts]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else None


def projection(points: list[tuple[date, float]], goal: float | None, due: date | None, today: date | None = None) -> dict:
    """Where the line is heading: pace per week, the projected day you hit the goal, on track or not."""
    today = today or date.today()
    if not points:
        return {'rate_week': None, 'eta': None, 'status': 'no_data'}
    slope = trend(points)
    cur = points[-1][1]
    out = {'current': cur, 'rate_week': round(slope * 7, 2) if slope is not None else None, 'eta': None, 'status': 'unknown', 'needed_week': None}
    if goal is None:
        return out
    left = goal - cur
    if due and due > today:
        out['needed_week'] = round(left / max(1, (due - today).days) * 7, 2)
    if abs(left) < 0.2:
        out['status'] = 'done'
        return out
    if slope is None:
        out['status'] = 'need_more'
        return out
    if slope * left > 0:                       # heading the right way
        eta = today + timedelta(days=math.ceil(left / slope))
        out['eta'] = eta.isoformat()
        out['status'] = 'on_track' if not due or eta <= due else 'behind'
    else:
        out['status'] = 'off_track'
    return out


def milestones(start: float, goal: float, points: list[tuple[date, float]], rate_day: float | None, step: float, today: date | None = None) -> list[dict]:
    """Even steps from start to goal: when each was reached, or when it should be."""
    today = today or date.today()
    if start is None or goal is None or step <= 0 or abs(goal - start) < step / 2:
        return []
    sign = 1 if goal > start else -1
    out, k = [], 1
    while k <= 12:
        mark = start + sign * step * k
        if sign * (mark - goal) > 0:
            mark = goal
        hit = next((d for d, v in points if sign * (v - mark) >= 0), None)
        item = {'value': round(mark, 1), 'done': bool(hit), 'day': hit.isoformat() if hit else None}
        if not hit and rate_day and points and sign * rate_day > 0:
            item['eta'] = (today + timedelta(days=math.ceil((mark - points[-1][1]) / rate_day))).isoformat()
        out.append(item)
        if mark == goal:
            break
        k += 1
    return out


# ---------------------------------------------------------------- treadmill
DEFAULT_PACES = {  # mph by experience: walk / steady / push / sprint; incline %
    'new': {'walk': 2.8, 'steady': 3.3, 'push': 3.8, 'sprint': 4.3, 'incline': 1.0},
    'some': {'walk': 3.0, 'steady': 4.5, 'push': 5.3, 'sprint': 6.2, 'incline': 1.0},
    'lots': {'walk': 3.3, 'steady': 5.5, 'push': 6.6, 'sprint': 7.8, 'incline': 1.0},
}
MAX_MPH, MAX_INCLINE = 12.0, 12.0


def default_paces(experience: str | None, age: int | None) -> dict:
    p = dict(DEFAULT_PACES.get(experience or 'some') or DEFAULT_PACES['some'])
    if age and age >= 60:
        p = {k: (round(v * .85, 1) if k != 'incline' else v) for k, v in p.items()}
    return p


def _seg(label, zone, secs, mph, incline, cue=''):
    return {'label': label, 'zone': zone, 'secs': int(secs), 'mph': round(max(0.5, min(MAX_MPH, mph)), 1),
            'incline': round(max(0, min(MAX_INCLINE, incline)), 1), 'cue': cue}


def treadmill_workouts(p: dict) -> list[dict]:
    """The library, scaled to someone's paces."""
    w, s, pu, sp, inc = p['walk'], p['steady'], p['push'], p['sprint'], p.get('incline', 1.0)
    out = []

    segs = [_seg('Warm-up walk', 'warm', 180, w, 1, 'Easy walk. Shoulders relaxed, tall posture.'),
            _seg('Warm-up build', 'warm', 180, (w + s) / 2, 1, 'A little quicker. We start the first round in 3 minutes.')]
    for r in range(1, 5):
        segs += [_seg(f'Round {r} · steady', 'steady', 90, s, inc + 1, 'Steady: you can talk, but you would rather not.'),
                 _seg(f'Round {r} · push', 'push', 150, pu, inc + 1 + (r > 2), 'Push: uncomfortable but you can hold it. Into the Target Zone.'),
                 _seg(f'Round {r} · sprint', 'sprint', 30, sp + (0.2 if r == 4 else 0), inc + 1, 'Sprint! Everything you have for 30 seconds.')]
    segs += [_seg('Recovery', 'recover', 120, w + 0.2, 1, 'Recover. Breathe in through your nose, slow everything down.'),
             _seg('Cool-down', 'cool', 240, w, 0, 'Cool-down. Great work. Let your heart rate come down.')]
    out.append({'id': 'sps30', 'title': 'Steady / Push / Sprint 30', 'kind': 'running', 'tag': 'Intervals',
                'about': 'Four rounds of steady, push and sprint. Built to rack up 12+ Target Zone minutes.', 'segments': segs})

    segs = [_seg('Warm-up', 'warm', 240, w, 1, 'Easy walk to get going.')]
    for i, g in enumerate([3, 5, 7, 8, 6, 8, 5, 8, 4]):
        segs.append(_seg(f'Climb {i + 1} · {g}%', 'push' if g >= 7 else 'steady', 180, w + 0.3, g,
                         'Lean slightly into the hill from your ankles, don’t hold the rails.' if g >= 7 else 'Short, quick steps up the hill.'))
    segs.append(_seg('Cool-down', 'cool', 240, w, 0, 'Flat and easy. Nice climbing.'))
    out.append({'id': 'hill35', 'title': 'Hill climb 35', 'kind': 'walking', 'tag': 'Walking',
                'about': 'Rolling hills up to 8% at a brisk walk. Low impact, big burn.', 'segments': segs})

    out.append({'id': '12330', 'title': '12-3-30 walk', 'kind': 'walking', 'tag': 'Walking',
                'about': '12% incline, 3 mph, 30 minutes, with a 3-minute ramp each side.',
                'segments': [_seg('Ramp up', 'warm', 180, min(3.0, w), 4, 'Easing into it. The hill is coming.'),
                             _seg('12-3-30', 'steady', 1800, 3.0, 12, 'Hands off the rails, short steps, steady breathing.'),
                             _seg('Ramp down', 'cool', 180, min(3.0, w), 2, 'Bring it down. You just climbed a mountain.')]})

    out.append({'id': 'cruise25', 'title': 'Heart-rate cruise 25', 'kind': 'running', 'tag': 'Zone 3',
                'about': 'Holds you in the Steady zone. With a heart-rate strap, Mavae nudges the speed to keep you there.', 'hr_zone': 3,
                'segments': [_seg('Warm-up', 'warm', 240, w, 1, 'Easy walk.'), _seg('Steady cruise', 'steady', 1080, s - 0.3, inc, 'Stay smooth. Conversational effort.'),
                             _seg('Cool-down', 'cool', 180, w, 0, 'Easy does it.')]})

    segs = [_seg('Warm-up', 'warm', 180, w, 1, 'Easy start.')]
    for i, secs in enumerate([60, 90, 120, 90, 60]):
        segs += [_seg(f'Push {secs // 60}:{secs % 60:02d}', 'push', secs, pu, inc + 1, 'Push. Find a rhythm and hold it.'),
                 _seg('Recover', 'recover', 90, w + 0.3, 1, 'Recover. Shake out your arms.')]
    segs.append(_seg('Cool-down', 'cool', 180, w, 0, 'Done. That ladder is no joke.'))
    out.append({'id': 'ladder20', 'title': 'Interval ladder 20', 'kind': 'running', 'tag': 'Intervals',
                'about': 'Pushes of 1, 1½, 2, 1½ and 1 minute with walking recoveries.', 'segments': segs})

    out.append({'id': 'mile', 'title': '1-mile walk test', 'kind': 'walking', 'tag': 'Test',
                'about': 'Walk one mile as fast as you can (no running). Your time tracks your fitness from test to test.', 'distance_mi': 1.0,
                'segments': [_seg('Warm-up', 'warm', 180, w, 1, 'Easy. The test starts after this.'),
                             _seg('1 mile, fast walk', 'push', 1200, s if s < 4.6 else 4.5, 1, 'Walk as fast as you can without running. Pump your arms.'),
                             _seg('Cool-down', 'cool', 180, w, 0, 'Test done. I’ve saved your time.')]})
    out.append({'id': 'track', 'title': 'Track run', 'kind': 'running', 'tag': 'Track', 'track': True,
                'about': 'Your own run on a virtual 400 m Olympic track: laps, lap splits and distance. You set the pace; I count the laps.',
                'segments': [_seg('Warm-up walk', 'warm', 180, w, 1, 'Easy walk onto the track. Lane 1 is yours.'),
                             _seg('Your run', 'steady', 3600, s, inc, 'Your pace. Use Speed + and − anytime; end the run whenever you like.'),
                             _seg('Cool-down', 'cool', 180, w, 0, 'Walk it off. Nice running.')]})
    for wk in out:
        wk['minutes'] = round(sum(x['secs'] for x in wk['segments']) / 60)
        wk['target_min'] = round(sum(x['secs'] for x in wk['segments'] if x['zone'] in ('push', 'sprint')) / 60)
    return out


def learn_paces(paces: dict, overrides: list[dict]) -> dict:
    """If someone keeps turning a zone up or down, their paces follow (half the average change, ±0.5 mph a session)."""
    out = dict(paces)
    by_zone: dict[str, list[float]] = {}
    for o in overrides or []:
        z = {'steady': 'steady', 'push': 'push', 'sprint': 'sprint', 'warm': 'walk', 'recover': 'walk', 'cool': 'walk'}.get(str(o.get('zone')))
        try:
            d = float(o.get('mph_delta') or 0)
        except (TypeError, ValueError):
            continue
        if z and abs(d) <= 3:
            by_zone.setdefault(z, []).append(d)
    for z, ds in by_zone.items():
        change = max(-0.5, min(0.5, sum(ds) / len(ds) / 2))
        out[z] = round(max(1.0, min(MAX_MPH, out.get(z, 3) + change)), 1)
    return out


# ---------------------------------------------------------------- shaping a workout
# Coach Mavae writes the exercises; these rules give every session the shape a trainer would:
# a warm-up for today's moves -> the main lift -> supersets -> a finisher -> a cool-down.
WARM_PREP = {
    'squat': 'Bodyweight squats × 10, slow',
    'hinge': 'Hip hinges × 10, then glute bridges × 10',
    'push': 'Arm circles × 10 each way, then wall push-ups × 10',
    'pull': 'Band pull-aparts or shoulder-blade squeezes × 15',
    'core': 'Dead bugs × 6 each side',
}
COOL_STRETCH = {
    'squat': 'Quads and hips: 30 s each side',
    'hinge': 'Hamstrings and glutes: 30 s each side',
    'push': 'Chest and shoulders: 30 s each side',
    'pull': 'Lats and upper back: 30 s',
    'core': 'Child’s pose: 30 s, slow breathing',
}
ORDER = {'squat': 0, 'hinge': 0, 'push': 1, 'pull': 1, 'other': 2, 'core': 3}
BIG = re.compile(r'\b(squat|deadlift|bench|press|row|pull-?up|chin-?up|lunge|thrust|clean|snatch)\b', re.I)
TREADMILL_OK = re.compile(r'\b(walk|walking|jog|jogging|run|running|treadmill|incline|hill|sprint)\b', re.I)
NO_TREADMILL = re.compile(r'\b(bike|cycle|cycling|row(?:er|ing)? machine|elliptical|stair|swim|jump rope|outdoor)\b', re.I)


def _is_warm(b: dict) -> bool:
    return bool(re.search(r'warm[- ]?up', b['name'], re.I))


def _is_cool(b: dict) -> bool:
    return bool(re.search(r'cool[- ]?down|stretch', b['name'], re.I))


def _clock(secs: int) -> str:
    return f'{round(secs / 60)} min' if secs >= 60 else f'{secs} s'


def treadmill_segments(paces: dict, secs: int, name: str = '') -> list[dict]:
    """A cardio block on the treadmill, scaled to someone's paces: intervals for a short finisher,
    a steady cruise for a long one, hills when the name asks for them."""
    w, s, pu = paces.get('walk', 3.0), paces.get('steady', 4.0), paces.get('push', 5.0)
    inc = paces.get('incline', 1.0)
    secs = max(120, min(int(secs or 600), 3600))
    if re.search(r'walk', name, re.I) and not re.search(r'interval|hill|push|brisk', name, re.I):
        return [_seg('Easy walk', 'warm', min(120, secs // 4), w, inc, 'Easy start. Tall posture.'),
                _seg('Brisk walk', 'steady', secs - min(120, secs // 4), w + 0.4, inc + 1, 'Brisk: you can talk, in short sentences.')]
    hills = bool(re.search(r'hill|incline|climb', name, re.I))
    if secs >= 1200 and not re.search(r'interval|hiit|sprint|hill', name, re.I):
        return [_seg('Warm-up', 'warm', 180, w, inc, 'Easy walk to get going.'),
                _seg('Steady', 'steady', secs - 360, s, inc, 'Smooth and steady. Conversational effort.'),
                _seg('Easy', 'cool', 180, w, 0, 'Bring it down.')]
    segs = [_seg('Build', 'warm', 60, (w + s) / 2, inc, 'Build up. Intervals start in a minute.')]
    left, r = secs - 60, 1
    while left >= 120:
        segs += [_seg(f'Round {r} · push', 'push', 60, w + 0.3 if hills else pu, (inc + 6) if hills else inc + 1,
                      'Climb! Lean in from the ankles, hands off the rails.' if hills else 'Push: hard but steady. Into the Target Zone.'),
                 _seg(f'Round {r} · recover', 'recover', 60, w, inc, 'Recover. Breathe it down.')]
        left -= 120
        r += 1
    if left > 0:
        segs.append(_seg('Easy', 'cool', left, w, 0, 'Easy finish.'))
    return segs


def shape_workout(blocks: list[dict], kind: str = 'strength', block: dict | None = None,
                  paces: dict | None = None) -> dict:
    """Classified blocks (see classify) -> the same moves in a trainer's order, with labels
    (A, B1/B2…), sections, a warm-up and cool-down built for today's moves, supersets where the
    phase calls for them, a pull move when a day only pushes, and treadmill segments for cardio."""
    blocks = [dict(b) for b in blocks]
    warm = [b for b in blocks if _is_warm(b)]
    cool = [b for b in blocks if _is_cool(b) and b not in warm]
    rest = [b for b in blocks if b not in warm and b not in cool]
    lifting = kind not in ('running', 'walking', 'cycling', 'cardio', 'yoga', 'mobility')
    strength = [b for b in rest if b['type'] == 'sets' or (b['type'] == 'timed' and b['pattern'] == 'core')]
    cardio = [b for b in rest if b not in strength]
    notes = []

    if lifting and strength:
        # big compound moves first, then accessories, core last (stable within each group)
        strength.sort(key=lambda b: (ORDER.get(b['pattern'], 2) - (0.5 if b['type'] == 'sets' and BIG.search(b['name']) else 0), 0))
        pats = {b['pattern'] for b in strength}
        if 'push' in pats and 'pull' not in pats and sum(1 for b in strength if b['pattern'] == 'push') >= 2:
            at = next((k for k, b in enumerate(strength) if b['pattern'] == 'core'), len(strength))
            strength.insert(at, {'type': 'sets', 'name': 'Band face pull', 'pattern': 'pull', 'cues': CUES['face pull'][1], 'sets': 2,
                             'reps': '15', 'lo': 12, 'hi': 15, 'rest_s': 45, 'tempo': '', 'load': '', 'note': 'Added to balance today’s pushing.',
                             'ex_id': None, 'added': True})
            notes.append('Added a pulling move so your shoulders stay balanced.')

    patterns = [b['pattern'] for b in strength] or [b['pattern'] for b in rest]
    used = [p for p in ('squat', 'hinge', 'push', 'pull', 'core') if p in patterns]

    if lifting and rest:
        prep = [WARM_PREP[p] for p in used][:3]
        if warm:
            w = warm[0]
            w['seconds'] = max(180, min(int(w.get('seconds') or 300), 900))
            w['sets'] = 1
            own = [c for c in (w.get('cues') or []) if c not in CUES['walk'][1]][:2]
            w['cues'] = (own or ['A few minutes of easy cardio to get warm']) + prep
            warm = [w]
        else:
            warm = [{'type': 'timed', 'name': 'Warm-up: easy cardio + movement prep', 'pattern': 'cardio', 'seconds': 360, 'sets': 1, 'rest_s': 0,
                     'cues': ['3 minutes easy walking or marching to get warm'] + (prep or ['Arm circles, leg swings, bodyweight squats']),
                     'note': 'Built for today’s moves.', 'ex_id': None, 'added': True}]
        if not cool:
            stretches = [COOL_STRETCH[p] for p in used][:3] or ['Hips, hamstrings and chest: 30 s each']
            cool = [{'type': 'timed', 'name': 'Cool-down: easy walk and stretch', 'pattern': 'cardio', 'seconds': 300, 'sets': 1, 'rest_s': 0,
                     'cues': ['2 minutes easy walking'] + stretches + ['Slow breathing: in for 4, out for 6'], 'note': '', 'ex_id': None, 'added': True}]
        for c in cool:
            c['sets'] = 1

    # labels and supersets: the first strength move stands alone (A); later ones pair up when
    # the phase is supersets, the session is a circuit, or there are 5+ moves, as long as the
    # two moves work different patterns (a push with a pull, legs with core...).
    pair = lifting and (kind == 'hiit' or len(strength) >= 5 or bool(block and (block.get('phase') == 2 or 'superset' in str(block.get('focus', '')).lower())))
    letter, i = 0, 0
    while i < len(strength):
        L = 'ABCDEFGHIJ'[min(letter, 9)]
        b = strength[i]
        nxt = strength[i + 1] if i + 1 < len(strength) else None
        if pair and i > 0 and nxt and nxt['pattern'] != b['pattern'] and b['sets'] == nxt['sets']:
            b.update(label=f'{L}1', group=L, section='main')
            nxt.update(label=f'{L}2', group=L, section='main')
            i += 2
        else:
            b.update(label=L, group=None, section='main')
            i += 1
        letter += 1

    for b in cardio:
        b.update(label='FINISH' if lifting else 'CARDIO', group=None, section='finisher' if lifting else 'main', sets=max(1, int(b.get('sets') or 1)))
    for b in warm:
        b.update(label='WARM-UP', group=None, section='warmup')
    for b in cool:
        b.update(label='COOL-DOWN', group=None, section='cooldown')

    out = warm + strength + cardio + cool
    if paces:
        for b in out:
            if b['type'] == 'timed' and b['pattern'] == 'cardio' and b['section'] in ('finisher', 'main') \
                    and TREADMILL_OK.search(b['name']) and not NO_TREADMILL.search(b['name']):
                b['treadmill'] = treadmill_segments(paces, b['seconds'] * max(1, b['sets']), b['name'])
                b['seconds'] = sum(s['secs'] for s in b['treadmill'])
                b['sets'] = 1

    secs = 0
    for b in out:
        if b['type'] == 'timed':
            secs += b['seconds'] * max(1, b['sets']) + b.get('rest_s', 0) * max(0, b['sets'] - 1)
        else:
            secs += b['sets'] * (b.get('hi', 10) * 4 + (0 if b.get('label', '').endswith('1') else b.get('rest_s', 60)))
    for b in out:
        b['dose'] = (f"{b['sets']} × {_clock(b['seconds'])}" if b['sets'] > 1 else _clock(b['seconds'])) if b['type'] == 'timed' \
            else f"{b['sets']} × {b.get('reps') or b.get('hi')}"
    return {'blocks': out, 'minutes': max(5, round(secs / 60)), 'notes': notes}


def outline(shaped: dict) -> list[dict]:
    """What the Today card shows: one line per station, supersets joined."""
    rows, seen = [], set()
    blocks = shaped['blocks']
    for b in blocks:
        if b.get('group'):
            if b['group'] in seen:
                continue
            seen.add(b['group'])
            pair = [x for x in blocks if x.get('group') == b['group']]
            rows.append({'label': ' / '.join(x['label'] for x in pair), 'section': 'main', 'name': ' + '.join(x['name'] for x in pair),
                         'dose': ' / '.join(x['dose'] for x in pair), 'sub': 'Superset: one straight into the other, rest after both',
                         'pattern': b['pattern']})
        else:
            sub = ' · '.join((b.get('cues') or [])[:3]) if b['section'] in ('warmup', 'cooldown') else (b.get('note') or '')
            if b.get('treadmill'):
                sub = 'On the treadmill: speed and incline set for you'
            rows.append({'label': b['label'], 'section': b['section'], 'name': b['name'], 'dose': b['dose'], 'sub': sub, 'pattern': b['pattern']})
    return rows
