"""Coach Mavae as a personal trainer: the program roadmap (phases, what changes each week and
why, where the goal line is heading), guided sessions (cues, targets from last time, rest,
heart-rate zones), the after-session debrief, the goals overview, and treadmill workouts.
The rules live in app/services/training.py."""
from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta

from flask import jsonify, request

from . import main_bp
from .. import db
from ..models import FitnessDay, FitnessExercise, FitnessGoal, FitnessTreadmill, FitnessWeight, FitnessWorkout, FoodEntry
from ..security import sanitize_text
from ..services import fitness_math as fm
from ..services import training as tr
from .fitness import DOW, _clean_exercises, _minor, _num, _numbers, _plan, _profile, _whose

YT = re.compile(r'(?:youtube\.com/(?:watch\?(?:.*&)?v=|embed/|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{11})')


# ---------------------------------------------------------------- data in
def _imperial(prof) -> bool:
    return (getattr(prof, 'units', None) or 'imperial') != 'metric'


def _age(prof) -> int | None:
    return fm.age_on(prof.birth_date) if prof and prof.birth_date else None


def _history(member: str, limit: int = 40) -> list[dict]:
    rows = (FitnessWorkout.query.filter(FitnessWorkout.member_name == member, FitnessWorkout.sets_json.isnot(None))
            .order_by(FitnessWorkout.started_at.desc()).limit(limit).all())
    out = []
    for w in rows:
        try:
            sets = json.loads(w.sets_json or '[]')
        except ValueError:
            sets = []
        if sets:
            out.append({'day': w.started_at.date() if w.started_at else date.today(), 'sets': sets})
    return out


def _weights(member: str, days: int = 200) -> list[tuple[date, float]]:
    rows = (FitnessWeight.query.filter(FitnessWeight.member_name == member, FitnessWeight.day >= date.today() - timedelta(days=days))
            .order_by(FitnessWeight.day).all())
    by_day: dict[date, float] = {}
    for r in rows:
        by_day[r.day] = r.kg
    return sorted(by_day.items())


def _days(member: str, n: int = 28) -> list[FitnessDay]:
    return (FitnessDay.query.filter(FitnessDay.member_name == member, FitnessDay.day >= date.today() - timedelta(days=n))
            .order_by(FitnessDay.day).all())


def _readiness(member: str) -> dict:
    days = _days(member)
    today = next((d for d in days if d.day == date.today()), None)
    past = [d.resting_hr for d in days if d.resting_hr and d.day < date.today()]
    base = sum(past) / len(past) if len(past) >= 5 else None
    return tr.readiness(today.sleep_min if today else None, today.resting_hr if today else None, base)


def _plan_body(p) -> dict:
    try:
        return json.loads(p.body_json or '{}') if p else {}
    except ValueError:
        return {}


def _week_of(p) -> int:
    start = p.starts_on or p.created_at.date()
    return max(1, (date.today() - start).days // 7 + 1)


def _blocks(p, prof) -> list[dict]:
    body = _plan_body(p)
    if isinstance(body.get('phases'), list) and body['phases']:        # Mavae wrote her own phases
        out = []
        for ph in body['phases'][:12]:
            if not isinstance(ph, dict):
                continue
            n = tr.phase_number(str(ph.get('name') or ''))
            base = dict(tr.PHASES.get(n) or tr.DELOAD) if 'deload' not in str(ph.get('name', '')).lower() else dict(tr.DELOAD)
            base.update({k: v for k, v in ph.items() if k in ('name', 'focus', 'why', 'sets', 'reps', 'tempo', 'rpe') and v})
            base.update(phase=0 if base is tr.DELOAD else n, start=int(_num(ph.get('start'), 1, 52) or 1), end=int(_num(ph.get('end'), 1, 52) or 1))
            out.append(base)
        if out:
            return out
    return tr.program_blocks(p.weeks or 4, tr.phase_number(p.phase or body.get('phase')), (prof.goal if prof else None) or 'health')


def _main_goal(member: str, prof) -> dict | None:
    """The weight goal: from the profile, else a weight goal Mavae set."""
    imperial = _imperial(prof)
    if prof and prof.goal_weight_kg and not _minor(member, prof):
        g = {'title': '', 'target_kg': prof.goal_weight_kg, 'due': prof.goal_date, 'id': None}
    else:
        row = FitnessGoal.query.filter_by(member_name=member, kind='weight', done=False).order_by(FitnessGoal.id).first()
        if not row or row.target_value is None:
            return None
        to_kg = (1 / tr.LB) if (row.unit or '').lower().startswith('lb') else 1
        g = {'title': row.title, 'target_kg': row.target_value * to_kg, 'due': row.due, 'id': row.id}
    pts = _weights(member)
    unit = 'lb' if imperial else 'kg'
    conv = tr.LB if imperial else 1
    start = pts[0][1] if pts else (prof.weight_kg if prof else None)
    proj = tr.projection(pts, g['target_kg'], g['due'])
    show = lambda kg: round(kg * conv, 1) if kg is not None else None  # noqa: E731
    lose = start is not None and g['target_kg'] < start
    if not g['title']:
        diff = abs((start or g['target_kg']) - g['target_kg']) * conv
        g['title'] = f"{'Lose' if lose else 'Reach'} {diff:.0f} {unit}" if start else f"Reach {show(g['target_kg'])} {unit}"
        if g['due']:
            g['title'] += f" by {g['due'].strftime('%b')} {g['due'].day}"
    rate_day = (proj['rate_week'] / 7) if proj.get('rate_week') is not None else None
    step = 5 / tr.LB if imperial else 2.5
    ms = tr.milestones(start, g['target_kg'], pts, rate_day, step) if start is not None else []
    done = (start - pts[-1][1]) if pts and start is not None else 0
    total = (start - g['target_kg']) if start is not None else 0
    return {
        'title': g['title'], 'goal_id': g['id'], 'unit': unit, 'start': show(start), 'current': show(pts[-1][1]) if pts else show(start),
        'target': show(g['target_kg']), 'due': g['due'].isoformat() if g['due'] else None,
        'progress': max(0.0, min(1.0, done / total)) if total else 0.0, 'changed': show(done) if pts else None,
        'rate_week': round(proj['rate_week'] * conv, 2) if proj.get('rate_week') is not None else None,
        'needed_week': round(proj['needed_week'] * conv, 2) if proj.get('needed_week') is not None else None,
        'eta': proj.get('eta'), 'status': proj.get('status'),
        'points': [{'day': d.isoformat(), 'v': show(v)} for d, v in pts[-120:]],
        'milestones': [dict(m, value=show(m['value'])) for m in ms],
    }


def _changes_for(exercises: list, history: list, prof, block: dict | None) -> list[dict]:
    out = []
    for ex in exercises or []:
        b = tr.classify(ex)
        if b['type'] != 'sets':
            continue
        pr = tr.progression(b, history, _imperial(prof))
        if pr.get('change') in ('up', 'level', 'down', 'tempo'):
            label = {'up': 'heavier', 'level': 'level up', 'down': 'lighter', 'tempo': 'slower tempo'}[pr['change']]
            out.append({'name': b['name'], 'change': pr['change'], 'label': label, 'why': pr['why']})
    return out


# ---------------------------------------------------------------- roadmap
def roadmap(member: str) -> dict:
    prof = _profile(member)
    p = _plan(member, 'training')
    out = {'plan': None, 'goal': _main_goal(member, prof), 'readiness': _readiness(member)}
    if not p:
        out['checkin'] = "No training plan yet. Ask me to build one: I'll lay out the phases, what changes each week and why, and where it takes you."
        return out
    body = _plan_body(p)
    week = min(_week_of(p), p.weeks or 1)
    blocks = _blocks(p, prof)
    start = p.starts_on or p.created_at.date()
    for b in blocks:
        b['from'] = (start + timedelta(weeks=b['start'] - 1)).isoformat()
        b['to'] = (start + timedelta(weeks=b['end'], days=-1)).isoformat()
        b['status'] = 'done' if b['end'] < week else 'now' if b['start'] <= week <= b['end'] else 'next'
    cur = tr.block_for_week(blocks, week)
    nxt = next((b for b in blocks if b['start'] > cur['end']), None)

    week_start = start + timedelta(weeks=week - 1)
    worked = {w.started_at.date() for w in FitnessWorkout.query.filter(FitnessWorkout.member_name == member,
                                                                        FitnessWorkout.started_at >= datetime.combine(week_start, datetime.min.time())).all()
              if w.started_at}
    history = _history(member)
    days = []
    for d in body.get('days') or []:
        name = str(d.get('day', ''))[:3].title()
        if name not in DOW:
            continue
        off = (DOW.index(name) - week_start.weekday()) % 7
        when = week_start + timedelta(days=off)
        days.append({'day': name, 'date': when.isoformat(), 'title': d.get('title') or 'Workout', 'focus': d.get('focus') or '',
                     'kind': d.get('kind') or 'strength', 'minutes': d.get('minutes') or 45,
                     'status': 'done' if when in worked else 'today' if when == date.today() else 'missed' if when < date.today() else 'next',
                     'changes': _changes_for(_clean_exercises(d.get('exercises')), history, prof, cur)[:2]})
    days.sort(key=lambda x: x['date'])

    zone = sum((w.zone_min or 0) for w in FitnessWorkout.query.filter(FitnessWorkout.member_name == member,
                                                                       FitnessWorkout.started_at >= datetime.combine(week_start, datetime.min.time())).all())
    out['plan'] = {'id': p.id, 'title': p.title, 'week': week, 'weeks': p.weeks or 1, 'starts_on': start.isoformat(),
                   'blocks': blocks, 'current': cur, 'next': nxt, 'days': days, 'zone_min_week': round(zone),
                   'progression': body.get('progression') or ''}
    out['checkin'] = _checkin(member, prof, out, week, cur, nxt, days)
    return out


def _short(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%b')} {d.day}"                   # not %-d: that only works on Linux


def _checkin(member, prof, rm, week, cur, nxt, days) -> str:
    """Coach Mavae's weekly note: what happened, what changes, why."""
    bits = []
    g = rm.get('goal')
    if g and g.get('changed') is not None and g['changed']:
        bits.append(f"You're {'down' if g['changed'] > 0 else 'up'} {abs(g['changed']):g} {g['unit']} so far"
                    + (f", on pace for {_short(g['eta'])}" if g.get('eta') and g['status'] == 'on_track' else '')
                    + ('.' if g['status'] != 'behind' else ', a little behind the date we set. Let’s tighten up food this week.'))
    ups = sum(1 for d in days for c in d['changes'] if c['change'] in ('up', 'level'))
    if ups:
        bits.append(f"{ups} lift{'s' if ups != 1 else ''} move up this week because you earned it.")
    sl = [d.sleep_min for d in _days(member, 7) if d.sleep_min]
    short = sum(1 for m in sl if m < 390)
    if short >= 2:
        bits.append(f"Sleep was under 6½ hours on {short} nights, so I'll keep your hardest day honest: stop at RPE 7.")
    missed = [d for d in days if d['status'] == 'missed']
    if missed:
        bits.append(f"You missed {', '.join(d['day'] for d in missed)}. No guilt: do the next one, don't double up.")
    if cur['phase'] == 0:
        bits.append('This is your deload week: half the sets, same weights, and the 1-mile walk test. Planned, not a step back.')
    elif nxt and nxt['start'] == week + 1:
        bits.append(f"Next week starts {nxt['name']}. {nxt['focus']} Why: {nxt['why']}")
    else:
        bits.append(f"We stay in {cur['name']} ({cur['reps']} reps, RPE {cur['rpe']}) and keep adding where you hit the top of the range.")
    r = rm.get('readiness') or {}
    if r.get('call') in ('easy', 'recover'):
        bits.append(f"Today: {r['plan']}")
    return ' '.join(bits) or "Log a few workouts and weigh-ins and I'll tell you exactly how it's going."


@main_bp.route('/api/fitness/roadmap')
def api_fitness_roadmap():
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    return jsonify({'ok': True, **roadmap(member)})


# ---------------------------------------------------------------- the guided session
def _media(name: str) -> dict:
    """The in-app demo for a move: the library's video, the start/finish photos and the steps."""
    from ..services import exercise_howto, howto_video
    row = FitnessExercise.query.filter(db.func.lower(FitnessExercise.name) == (name or '').strip().lower()).first()
    how = exercise_howto.howto(name) or {}
    return {'video': (row.video_url or '') if row else '', 'image': (f'/fitness/exercise-image/{row.id}' if row and row.image_file else ''),
            'frames': how.get('frames') or [], 'steps': how.get('steps') or [],
            'youtube': howto_video.video_for(name, search_now=False)}   # saved ones only; the session asks for the rest when opened


def session_plan(member: str, title: str, kind: str, exercises: list) -> dict:
    prof = _profile(member)
    imperial = _imperial(prof)
    p = _plan(member, 'training')
    cur = tr.block_for_week(_blocks(p, prof), min(_week_of(p), p.weeks or 1)) if p else None
    ready = _readiness(member)
    history = _history(member)
    shaped = tr.shape_workout([tr.classify(x) for x in _clean_exercises(exercises)], kind, cur, _paces(member, prof))
    blocks = shaped['blocks']
    changes = []
    for b in blocks:
        b.update(_media(b['name']))
        if b['type'] != 'sets':
            continue
        if cur:
            b['tempo'] = b['tempo'] or cur.get('tempo') or ''
            b['rpe'] = int(cur.get('rpe') or 7)
        else:
            b['rpe'] = 7
        if ready['call'] == 'easy':
            b['sets'] = max(1, b['sets'] - 1)
            b['rpe'] = min(b['rpe'], 6)
        pr = tr.progression(b, history, imperial)
        b['progress'] = pr
        if pr.get('change') == 'level' and pr.get('next_name'):
            b['was'] = b['name']
            b['name'] = pr['next_name']
            b.update(_media(b['name']))
            b['cues'] = tr.cues_for(b['name'])[1] or b['cues']
        if pr.get('change') in ('up', 'level', 'down'):
            changes.append(pr['why'])
        b['easier'] = tr.ladder_step(b['name'], b['pattern'], -1)
        b['harder'] = tr.ladder_step(b['name'], b['pattern'], 1)
    focus = (cur['focus'] if cur else 'Good form first, then effort.') + (f" Biggest change: {changes[0]}" if changes else '')
    return {'title': title, 'kind': kind, 'blocks': blocks, 'minutes': shaped['minutes'], 'notes': shaped['notes'], 'focus': focus, 'phase': cur['name'] if cur else '',
            'phase_why': cur['why'] if cur else '', 'readiness': ready, 'zones': tr.zones_for(_age(prof)), 'imperial': imperial,
            'rules': ['Double progression: hit the top of the rep range at RPE 7 on every set, then the weight goes up',
                      f'{tr.TARGET_ZONE_GOAL_MIN}+ Target Zone minutes (80%+ of max heart rate) on cardio days',
                      'A deload week after every 8 weeks, sooner if sleep or resting heart rate slip',
                      'Pain is a stop sign: tell me and I swap the move']}


def today_outline(member: str, today: dict) -> dict:
    """The Today card's preview of a planned session: the same shaping the session uses."""
    prof = _profile(member)
    p = _plan(member, 'training')
    cur = tr.block_for_week(_blocks(p, prof), min(_week_of(p), p.weeks or 1)) if p else None
    shaped = tr.shape_workout([tr.classify(x) for x in today.get('exercises') or []], today.get('kind') or 'strength', cur, _paces(member, prof))
    return {'outline': tr.outline(shaped), 'minutes': shaped['minutes'], 'notes': shaped['notes'],
            'target_rpe': int(cur.get('rpe') or 7) if cur else 7, 'phase_name': cur['name'] if cur else ''}


@main_bp.route('/api/fitness/session', methods=['POST'])
def api_fitness_session():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    title = sanitize_text(str(data.get('title') or 'Workout'))[:160]
    kind = str(data.get('kind') or 'strength')[:20]
    return jsonify({'ok': True, **session_plan(member, title, kind, data.get('exercises') or [])})


@main_bp.route('/api/fitness/debrief', methods=['POST'])
def api_fitness_debrief():
    """After a session: how hard, how you feel, anything hurt. Mavae recaps and sets next time."""
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    w = FitnessWorkout.query.filter_by(id=int(_num(data.get('workout_id'), 1, 10 ** 9) or 0), member_name=member).first()
    if not w:
        return jsonify({'ok': False, 'error': 'That workout is not saved yet.'}), 404
    effort = int(_num(data.get('effort'), 1, 10) or 0) or None
    energy = int(_num(data.get('energy'), 1, 5) or 0) or None
    where = sanitize_text(str(data.get('pain_where') or ''))[:120]
    pain = bool(data.get('pain')) or bool(where)
    w.debrief_json = json.dumps({'effort': effort, 'energy': energy, 'pain': pain, 'pain_where': where})
    if effort:
        w.rpe = effort
    db.session.commit()

    prof = _profile(member)
    sets = json.loads(w.sets_json or '[]')
    lifts = {s['exercise'] for s in sets if s.get('reps')}
    nexts = []
    history = _history(member)
    for name in list(lifts)[:8]:
        b = tr.classify({'name': name, 'sets': sum(1 for s in sets if s['exercise'] == name), 'reps': f"{min(s.get('reps') or 0 for s in sets if s['exercise'] == name)}-{max(s.get('reps') or 0 for s in sets if s['exercise'] == name)}"})
        plan = _plan(member, 'training')
        planned = None
        if plan:
            for d in _plan_body(plan).get('days') or []:
                for ex in d.get('exercises') or []:
                    if str(ex.get('name', '')).strip().lower() == name.strip().lower():
                        planned = ex
        if planned:
            b = tr.classify(planned)
        pr = tr.progression(b, history, _imperial(prof))
        if pr.get('change') in ('up', 'level', 'down', 'tempo'):
            nexts.append(f"{name}: {pr['why']}")
    bits = [f"Logged {len(sets)} set{'s' if len(sets) != 1 else ''} in {w.duration_min} minutes" + (f", {w.zone_min:.0f} Target Zone minutes" if w.zone_min else '') + '.']
    if effort and effort >= 9:
        bits.append('That was a 9+: great effort, and next time I’ll keep the weights the same so you can own them.')
    elif effort and effort <= 5:
        bits.append('Felt easy, so next time asks a little more of you.')
    if energy and energy <= 2:
        bits.append('Low energy today: prioritise sleep and a protein-rich dinner tonight.')
    if pain:
        bits.append(f"You flagged pain{' in your ' + where if where else ''}. I'll swap any move that loads it next time; if it's sharp or lasts more than a few days, check with a doctor or physio.")
    return jsonify({'ok': True, 'recap': ' '.join(bits), 'next_time': nexts[:5]})


# ---------------------------------------------------------------- goals overview
def _habits(member: str, prof) -> list[dict]:
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    workouts = FitnessWorkout.query.filter(FitnessWorkout.member_name == member,
                                           FitnessWorkout.started_at >= datetime.combine(monday, datetime.min.time())).count()
    target_w = (prof.days_per_week if prof else None) or 3
    days = _days(member, 7)
    out = [{'name': f'{target_w} workouts a week', 'value': workouts, 'target': target_w, 'label': f'{workouts} / {target_w}',
            'progress': min(1.0, workouts / target_w)}]
    nums = _numbers(member, prof) if prof else {}
    protein_t = nums.get('protein_g') if isinstance(nums, dict) else None
    if protein_t:
        per_day: dict = {}
        for f in FoodEntry.query.filter(FoodEntry.member_name == member, FoodEntry.day >= today - timedelta(days=6)).all():
            per_day[f.day] = per_day.get(f.day, 0) + (f.protein_g or 0)
        for d in days:
            if d.protein_g and d.day not in per_day:
                per_day[d.day] = d.protein_g
        if per_day:
            avg = sum(per_day.values()) / len(per_day)
            out.append({'name': f'Protein {protein_t:.0f} g a day', 'value': round(avg), 'target': round(protein_t), 'label': f'avg {avg:.0f} g',
                        'progress': min(1.0, avg / protein_t)})
    sleeps = [d.sleep_min for d in days if d.sleep_min]
    if sleeps:
        good = sum(1 for m in sleeps if m >= 420)
        out.append({'name': 'Sleep 7 h+', 'value': good, 'target': len(sleeps), 'label': f'{good} of {len(sleeps)} nights', 'progress': good / len(sleeps)})
    steps = [d.steps for d in days if d.steps]
    if steps:
        goal = 10000 if _minor(member, prof) else 8000
        avg = sum(steps) / len(steps)
        out.append({'name': f'{goal:,} steps', 'value': round(avg), 'target': goal, 'label': f'avg {avg:,.0f}', 'progress': min(1.0, avg / goal)})
    return out


@main_bp.route('/api/fitness/goals/overview')
def api_fitness_goals_overview():
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    prof = _profile(member)
    main = _main_goal(member, prof)
    others = []
    for g in FitnessGoal.query.filter_by(member_name=member, done=False).order_by(FitnessGoal.id).all():
        if main and g.id == main.get('goal_id'):
            continue
        item = {'id': g.id, 'title': g.title, 'unit': g.unit or '', 'start': g.start_value, 'current': g.current_value, 'target': g.target_value,
                'due': g.due.isoformat() if g.due else None, 'status': g.status or '', 'eta': None, 'progress': 0.0}
        if None not in (g.start_value, g.current_value, g.target_value) and g.target_value != g.start_value:
            item['progress'] = max(0.0, min(1.0, (g.current_value - g.start_value) / (g.target_value - g.start_value)))
            days = max(1, (date.today() - (g.created_at.date() if g.created_at else date.today())).days)
            rate = (g.current_value - g.start_value) / days
            if rate and (g.target_value - g.current_value) / rate > 0:
                item['eta'] = (date.today() + timedelta(days=round((g.target_value - g.current_value) / rate))).isoformat()
        others.append(item)
    habits = _habits(member, prof)
    weak = min(habits, key=lambda h: h['progress']) if habits else None
    tips = {'Sleep': "Sleep is the one slipping. Lights out 30 minutes earlier on weeknights: it's the cheapest fat-loss tool there is.",
            'Protein': 'Protein is short. Add a palm of protein to breakfast (eggs, Greek yogurt) and it closes most of the gap.',
            'steps': 'Steps are low. A 10-minute walk after each meal adds about 3,000 and helps blood sugar too.',
            'workouts': "Workouts are behind this week. Even a 20-minute session keeps the streak; I'll make it count."}
    note = next((v for k, v in tips.items() if weak and k.lower() in weak['name'].lower() and weak['progress'] < .85), None)
    return jsonify({'ok': True, 'main': main, 'goals': others, 'habits': habits,
                    'note': note or ('Every habit is on track this week. Keep doing exactly this.' if habits else '')})


# ---------------------------------------------------------------- treadmill
def _tm(member: str, create: bool = False) -> FitnessTreadmill | None:
    row = FitnessTreadmill.query.filter_by(member_name=member).first()
    if row is None and create:
        row = FitnessTreadmill(member_name=member)
        db.session.add(row)
    return row


def _paces(member: str, prof) -> dict:
    row = _tm(member)
    try:
        saved = json.loads(row.paces_json) if row and row.paces_json else None
    except ValueError:
        saved = None
    base = tr.default_paces((prof.experience if prof else None), _age(prof))
    if isinstance(saved, dict):
        base.update({k: float(v) for k, v in saved.items() if k in base and isinstance(v, (int, float))})
    return base


def _scenic(row) -> list[dict]:
    try:
        return json.loads(row.scenic_json) if row and row.scenic_json else []
    except ValueError:
        return []


@main_bp.route('/api/fitness/treadmill')
def api_fitness_treadmill():
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    prof = _profile(member)
    row = _tm(member)
    paces = _paces(member, prof)
    try:
        tests = json.loads(row.mile_tests_json) if row and row.mile_tests_json else []
    except ValueError:
        tests = []
    return jsonify({'ok': True, 'paces': paces, 'workouts': tr.treadmill_workouts(paces), 'scenic': _scenic(row), 'activation_code': _code(row),
                    'zones': tr.zones_for(_age(prof)), 'mile_tests': tests[-10:], 'limits': {'mph': tr.MAX_MPH, 'incline': tr.MAX_INCLINE}})


def _cipher():
    from .communication import _chat_cipher
    return _chat_cipher()


def _code(row) -> str:
    """The treadmill's own iFit unlock code (the browser sends it to the treadmill to take control)."""
    if not row or not row.activation_code_enc:
        return ''
    try:
        return _cipher().decrypt(row.activation_code_enc.encode()).decode()
    except Exception:
        return ''


@main_bp.route('/api/fitness/treadmill/code', methods=['POST'])
def api_fitness_treadmill_code():
    """Save (or clear) this treadmill's 72-character iFit activation code, captured from the iFit app."""
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    code = re.sub(r'[^0-9a-fA-F]', '', str(data.get('code') or '')).lower()
    if code and len(code) != 72:
        return jsonify({'ok': False, 'error': f'An activation code is 72 characters (0-9, a-f). That one has {len(code)}.'}), 400
    row = _tm(member, create=True)
    row.activation_code_enc = _cipher().encrypt(code.encode()).decode() if code else None
    db.session.commit()
    return jsonify({'ok': True, 'saved': bool(code)})


@main_bp.route('/api/fitness/treadmill/paces', methods=['POST'])
def api_fitness_treadmill_paces():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    paces = {}
    for k, hi in (('walk', 5), ('steady', 10), ('push', tr.MAX_MPH), ('sprint', tr.MAX_MPH), ('incline', tr.MAX_INCLINE)):
        v = _num(data.get(k), 0, hi)
        if v is not None:
            paces[k] = round(v, 1)
    row = _tm(member, create=True)
    row.paces_json = json.dumps(paces)
    db.session.commit()
    prof = _profile(member)
    p = _paces(member, prof)
    return jsonify({'ok': True, 'paces': p, 'workouts': tr.treadmill_workouts(p)})


@main_bp.route('/api/fitness/treadmill/scenic', methods=['POST'])
def api_fitness_treadmill_scenic():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    row = _tm(member, create=True)
    items = _scenic(row)
    if data.get('remove'):
        items = [x for x in items if x.get('id') != str(data['remove'])]
    else:
        m = YT.search(str(data.get('url') or ''))
        if not m:
            return jsonify({'ok': False, 'error': 'Paste a YouTube link to a walking or running route video.'}), 400
        if not any(x['id'] == m.group(1) for x in items):
            items.append({'id': m.group(1), 'title': sanitize_text(str(data.get('title') or ''))[:100] or 'Scenic route'})
        items = items[-40:]
    row.scenic_json = json.dumps(items)
    db.session.commit()
    return jsonify({'ok': True, 'scenic': items})


@main_bp.route('/api/fitness/treadmill/done', methods=['POST'])
def api_fitness_treadmill_done():
    """A finished treadmill workout: logged like any workout, and the paces learn from your changes."""
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    prof = _profile(member)
    secs = int(_num(data.get('seconds'), 60, 6 * 3600) or 0)
    if not secs:
        return jsonify({'ok': False, 'error': 'That was too short to save.'}), 400
    kind = 'walking' if data.get('kind') == 'walking' else 'running'
    title = sanitize_text(str(data.get('title') or 'Treadmill'))[:160]
    miles = _num(data.get('distance_mi'), 0, 100) or 0
    minutes = max(1, round(secs / 60))
    w = FitnessWorkout(member_name=member, source='manual', kind=kind, title=f'🏃 {title}', started_at=datetime.now() - timedelta(seconds=secs),
                       duration_min=minutes, distance_m=round(miles * 1609.344) if miles else None,
                       avg_hr=int(_num(data.get('avg_hr'), 30, 240) or 0) or None, max_hr=int(_num(data.get('max_hr'), 30, 240) or 0) or None,
                       zone_min=_num(data.get('zone_min'), 0, 600),
                       calories=fm.workout_kcal(kind, minutes, prof.weight_kg if prof else None),
                       sets_json=json.dumps([{'exercise': title, 'seconds': secs, 'distance_mi': round(miles, 2)}]))
    db.session.add(w)
    row = _tm(member, create=True)
    old = _paces(member, prof)
    new = tr.learn_paces(old, data.get('overrides') or [])
    if new != old:
        row.paces_json = json.dumps(new)
    mile = _num(data.get('mile_time_s'), 300, 3600)
    if mile:
        try:
            tests = json.loads(row.mile_tests_json) if row.mile_tests_json else []
        except ValueError:
            tests = []
        tests.append({'day': date.today().isoformat(), 'seconds': int(mile), 'avg_hr': w.avg_hr})
        row.mile_tests_json = json.dumps(tests[-30:])
    db.session.commit()
    from .fitness_social import post_workout
    try:
        post_workout(member, w)
        db.session.commit()
    except Exception:          # sharing is a nice-to-have
        db.session.rollback()
    moved = [k for k in new if new[k] != old.get(k)]
    msg = f"Saved: {minutes} min, {miles:.2f} mi" + (f", {w.zone_min:.0f} Target Zone minutes" if w.zone_min else '') + '.'
    if moved:
        msg += ' I nudged your ' + ', '.join(moved) + ' pace to match what you actually ran.'
    if mile:
        msg += f" Mile test: {int(mile) // 60}:{int(mile) % 60:02d}."
    return jsonify({'ok': True, 'workout_id': w.id, 'message': msg, 'paces': new})


@main_bp.route('/api/fitness/treadmill/diag', methods=['POST'])
def api_fitness_treadmill_diag():
    """What the treadmill said while connecting (model reference, firmware, which activation codes it refused),
    written to the Hub log so a failed unlock can be worked out later."""
    from flask import current_app
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    text = sanitize_text(str(data.get('text') or ''))[:8000]
    current_app.logger.info('Treadmill connect for %s (control %s):\n%s', member, 'yes' if data.get('controllable') else 'NO', text)
    return jsonify({'ok': True})


# ---------------------------------------------------------------- progress tab
@main_bp.route('/api/fitness/progress')
def api_fitness_progress():
    """Progress at a glance: a 12-week calendar (done, missed, rest) and the main lifts
    (best set, change over 4 weeks, last time)."""
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    prof = _profile(member)
    imperial = _imperial(prof)
    today = date.today()
    first = today - timedelta(days=today.weekday() + 7 * 11)          # Monday, 12 weeks back
    rows = (FitnessWorkout.query.filter(FitnessWorkout.member_name == member,
                                        FitnessWorkout.started_at >= datetime.combine(first, datetime.min.time()) - timedelta(days=120))
            .order_by(FitnessWorkout.started_at).all())
    worked: dict[date, list[str]] = {}
    for w in rows:
        if w.started_at and w.started_at.date() >= first:
            worked.setdefault(w.started_at.date(), []).append(w.title or 'Workout')
    p = _plan(member, 'training')
    planned_days = {str(d.get('day', ''))[:3].title() for d in (_plan_body(p).get('days') or []) if isinstance(d, dict)} if p else set()
    p_start = (p.starts_on or p.created_at.date()) if p else None
    cal, planned, done = [], 0, 0
    for i in range((today - first).days + 1):
        d = first + timedelta(days=i)
        plan_day = bool(p_start and d >= p_start and DOW[d.weekday()] in planned_days)
        state = 'done' if d in worked else 'today' if d == today and plan_day else 'missed' if plan_day and d < today else 'rest'
        planned += plan_day and d <= today and state != 'today'
        done += state == 'done' and plan_day
        cal.append({'day': d.isoformat(), 'state': state, 'what': ', '.join(worked.get(d, []))[:80]})

    show = (lambda kg: f'{round(kg * tr.LB / 2.5) * 2.5:g} lb') if imperial else (lambda kg: f'{round(kg * 2) / 2:g} kg')
    lifts: dict[str, dict] = {}
    cutoff = today - timedelta(days=28)
    for w in rows:
        try:
            sets = json.loads(w.sets_json or '[]')
        except ValueError:
            continue
        day = w.started_at.date() if w.started_at else today
        for st in sets if isinstance(sets, list) else []:
            if not isinstance(st, dict) or not st.get('exercise') or st.get('seconds'):
                continue
            kg, reps = float(st.get('weight_kg') or 0), int(st.get('reps') or 0)
            if not reps:
                continue
            key = tr._norm(st['exercise'])
            L = lifts.setdefault(key, {'name': str(st['exercise'])[:80], 'sessions': set(), 'best': (0, 0), 'before': (0, 0), 'last': None})
            L['sessions'].add(day)
            score = (kg, reps)
            if score > L['best']:
                L['best'] = score
            if day <= cutoff and score > L['before']:
                L['before'] = score
            L['last'] = day
    out = []
    for L in sorted(lifts.values(), key=lambda x: (-len(x['sessions']), x['name']))[:8]:
        kg, reps = L['best']
        bk, br = L['before']
        if not br:
            change = 'new'
        elif kg and bk and kg > bk + 0.1:
            change = f"+{show(kg - bk)}"
        elif not kg and reps > br:
            change = f'+{reps - br} reps'
        else:
            change = 'same'
        out.append({'name': L['name'], 'best': f"{reps} × {show(kg)}" if kg else f'{reps} reps', 'change': change,
                    'last': L['last'].isoformat() if L['last'] else None, 'sessions': len(L['sessions'])})
    return jsonify({'ok': True, 'calendar': cal, 'planned': planned, 'done': done, 'lifts': out})
