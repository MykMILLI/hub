"""Fitness › Plan: a personal trainer's program, continued in Home Hub (see app/services/trainer_program.py).

GET  /fitness/plan                         the page (trainer-app look: Upcoming / Past, a workout, the weigh-in)
GET  /api/fitness/program                  this week and what's next, steps today
GET  /api/fitness/program/session?date=    one day's workout with this week's reps, suggested weights, last time, swaps
POST /api/fitness/program/log              save the sets of a workout (weight, reps, how it felt)
POST /api/fitness/program/swap             swap a move (today only, or for good) within the person's rules
POST /api/fitness/program/weighin          Monday weigh-in: weight, waist, hips
POST /api/fitness/program/block            add the next block; refused with the reasons when it breaks the rules
POST /api/fitness/program/check            tick a daily check (e.g. the dog walk) on or off for a date
GET  /api/fitness/program/meals            the program's meal plan, with this week's habit
"""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta

from flask import current_app, jsonify, redirect, render_template, request

from . import main_bp
from .. import db
from ..models import FitnessDay, FitnessMeasure, FitnessPlan, FitnessPhoto, FitnessWeight, FitnessWorkout
from ..security import sanitize_text
from ..services import trainer_program as tp
from .fitness import _viewer, _whose

LB = 0.45359237
CM_PER_IN = 2.54


# ---------------------------------------------------------------- the program
def _bundled(member: str) -> dict | None:
    """A program written for this person and shipped with Home Hub (app/fitness_programs/<name>.json; not under data/, which deploys skip)."""
    path = os.path.join(current_app.root_path, 'fitness_programs', f'{(member or "").strip().lower()}.json')
    try:
        with open(path, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if str(data.get('member', '')).strip().lower() == member.strip().lower() else None


def program_row(member: str, seed: bool = True) -> FitnessPlan | None:
    rows = FitnessPlan.query.filter_by(member_name=member, kind='training', active=True).order_by(FitnessPlan.id.desc()).all()
    for row in rows:
        body = _body(row) or {}
        if body.get('style') == 'trainer':
            return _refresh(row, body, member) if seed else row
    if not seed:
        return None
    data = _bundled(member)
    if not data:
        return None
    for row in rows:                                       # her trainer's plan replaces any plan Mavae made
        row.active = False
    first = (data.get('blocks') or [{}])[0]
    row = FitnessPlan(member_name=member, kind='training', title=data.get('title') or 'My plan', phase=first.get('name', ''),
                      starts_on=date.fromisoformat(first['starts']) if first.get('starts') else date.today(),
                      weeks=sum(int(b.get('weeks') or 4) for b in data.get('blocks') or []) or 4, body_json=json.dumps(data), active=True)
    db.session.add(row)
    db.session.commit()
    return row


KEEP = ('checks', 'swaps', 'day_swaps')         # the person's own changes survive a newer program file


def _refresh(row, body: dict, member: str):
    """A newer version of the shipped program file replaces the stored one, keeping the person's swaps and checks."""
    data = _bundled(member)
    if not data or int(data.get('version') or 0) <= int(body.get('version') or 0):
        return row
    for k in KEEP:
        if body.get(k):
            data[k] = body[k]
    avoid = ((body.get('rules') or {}).get('avoid') or [])
    if avoid:
        rules = data.setdefault('rules', {})
        rules['avoid'] = sorted(set(rules.get('avoid') or []) | set(avoid))
    first = (data.get('blocks') or [{}])[0]
    row.title = data.get('title') or row.title
    row.weeks = sum(int(b.get('weeks') or 4) for b in data.get('blocks') or []) or row.weeks
    if first.get('starts'):
        row.starts_on = date.fromisoformat(first['starts'])
    _save(row, data)
    return row


def _body(row) -> dict:
    try:
        return json.loads(row.body_json or '{}') if row else {}
    except ValueError:
        return {}


def _save(row, program: dict) -> None:
    row.body_json = json.dumps(program)
    db.session.commit()


def _logged(member: str, since: date) -> dict[str, FitnessWorkout]:
    rows = (FitnessWorkout.query.filter(FitnessWorkout.member_name == member, FitnessWorkout.source == 'plan',
                                        FitnessWorkout.started_at >= datetime.combine(since, datetime.min.time())).all())
    return {w.started_at.date().isoformat(): w for w in rows if w.started_at}


def _walks(member: str, since: date) -> set[str]:
    rows = (FitnessWorkout.query.filter(FitnessWorkout.member_name == member, FitnessWorkout.kind.in_(['walking', 'walk', 'cardio', 'running']),
                                        FitnessWorkout.started_at >= datetime.combine(since, datetime.min.time())).all())
    return {w.started_at.date().isoformat() for w in rows if w.started_at and (w.duration_min or 0) >= 15}


def _sets(w: FitnessWorkout) -> list[dict]:
    try:
        return json.loads(w.sets_json or '[]')
    except ValueError:
        return []


def last_time(member: str, name: str, before: date) -> dict | None:
    """The most recent logged sets of a move (before `before`): {'date', 'reps', 'sets': [{weight, reps}]}."""
    rows = (FitnessWorkout.query.filter(FitnessWorkout.member_name == member, FitnessWorkout.source == 'plan',
                                        FitnessWorkout.started_at < datetime.combine(before, datetime.min.time()))
            .order_by(FitnessWorkout.started_at.desc()).limit(40).all())
    key = name.strip().lower()
    for w in rows:
        mine = [s for s in _sets(w) if str(s.get('name', '')).strip().lower() == key]
        if mine:
            return {'date': w.started_at.date().isoformat(), 'reps': str(mine[0].get('target') or ''),
                    'sets': [{'weight': s.get('weight'), 'reps': s.get('reps')} for s in mine]}
    return None


def _apply_day_swaps(program: dict, plan: dict) -> dict:
    swaps = (program.get('day_swaps') or {}).get(plan['date']) or {}
    for e in plan.get('exercises') or []:
        if e['name'] in swaps:
            e['was'], e['name'] = e['was'] or e['name'], swaps[e['name']]
    return plan


def _day(program: dict, day: date) -> dict:
    return _apply_day_swaps(program, tp.day_plan(program, day))


# ---------------------------------------------------------------- page
@main_bp.route('/fitness/plan')
def fitness_plan_page():
    member = _viewer()
    if not member:
        return redirect('/login')
    return render_template('fitness_plan.html', member=member)


@main_bp.route('/api/fitness/program')
def api_fitness_program():
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    row = program_row(member)
    if not row:
        return jsonify({'ok': True, 'program': None})
    program = _body(row)
    today = date.today()
    logged = _logged(member, today - timedelta(days=35))
    walks = _walks(member, today - timedelta(days=35))
    upcoming = []
    for i in range(7):
        d = _day(program, today + timedelta(days=i))
        d['done'] = d['date'] in logged if d['kind'] == 'strength' else d['date'] in walks if d['kind'] == 'cardio' else False
        upcoming.append(d)
    past = []
    for i in range(1, 29):
        d = _day(program, today - timedelta(days=i))
        if d['kind'] == 'rest':
            continue
        w = logged.get(d['date'])
        d['done'] = bool(w) if d['kind'] == 'strength' else d['date'] in walks
        if w:
            d['logged'] = _sets(w)
        past.append(d)
    checks = program.get('checks') or {}
    for d in upcoming + past:
        if d.get('daily'):
            d['checked'] = list(checks.get(d['date']) or [])
    head = _day(program, today)
    steps = FitnessDay.query.filter_by(member_name=member, day=today).first()
    return jsonify({'ok': True, 'program': {'title': row.title, 'block': head.get('block', ''), 'week': head.get('week', 0),
                                            'weeks': head.get('weeks', 4), 'reps': tp.reps_for_week(program, head.get('week', 0)),
                                            'sets': int(program.get('sets') or 3), 'steps_goal': int(program.get('steps') or 10000),
                                            'steps_today': (steps.steps or 0) if steps else 0, 'phase': head.get('phase', ''),
                                            'has_meals': bool(program.get('meals'))},
                    'upcoming': upcoming, 'past': past})


@main_bp.route('/api/fitness/program/session')
def api_fitness_program_session():
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    row = program_row(member)
    if not row:
        return jsonify({'ok': False, 'error': 'No plan yet.'}), 404
    program = _body(row)
    try:
        day = date.fromisoformat(request.args.get('date') or date.today().isoformat())
    except ValueError:
        return jsonify({'ok': False, 'error': 'Bad date.'}), 400
    plan = _day(program, day)
    if plan['kind'] != 'strength':
        return jsonify({'ok': True, 'day': plan})
    w = _logged(member, day).get(day.isoformat())
    saved = _sets(w) if w else []
    for e in plan['exercises']:
        last = last_time(member, e['name'], day)
        e['last'] = last
        e['suggest'] = tp.suggest(program, e['name'], e.get('reps') or plan['reps'], last, ex=e)
        e['swaps'] = tp.swap_options(program, e['name'])
        e['done_sets'] = [x for x in saved if x.get('name') == e['name']]
    return jsonify({'ok': True, 'day': plan})


@main_bp.route('/api/fitness/program/log', methods=['POST'])
def api_fitness_program_log():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    row = program_row(member)
    if not row:
        return jsonify({'ok': False, 'error': 'No plan yet.'}), 404
    program = _body(row)
    try:
        day = date.fromisoformat(str(data.get('date') or date.today().isoformat()))
    except ValueError:
        return jsonify({'ok': False, 'error': 'Bad date.'}), 400
    plan = _day(program, day)
    if plan['kind'] != 'strength':
        return jsonify({'ok': False, 'error': 'That day has no workout.'}), 400
    names = {e['name']: e for e in plan['exercises']}
    sets = []
    for ex in data.get('exercises') or []:
        name = sanitize_text(str(ex.get('name') or ''))[:150]
        if name not in names:
            continue
        target = names[name].get('reps') or plan['reps']
        for i, s in enumerate((ex.get('sets') or [])[:6], start=1):
            reps = int(s.get('reps') or 0) if str(s.get('reps') or '').isdigit() else 0
            if reps <= 0:
                continue
            try:
                weight = round(float(s.get('weight')), 1) if s.get('weight') not in (None, '') else None
            except (TypeError, ValueError):
                weight = None
            sets.append({'name': name, 'label': str(ex.get('label') or '')[:4], 'set': i, 'reps': min(reps, 100),
                         'weight': weight if weight is None or 0 < weight <= 999 else None, 'unit': 'lb', 'target': target,
                         'feel': str(ex.get('feel') or '')[:10]})
    w = _logged(member, day).get(day.isoformat())
    if w is None:
        w = FitnessWorkout(member_name=member, source='plan', external_id=f'plan-{day.isoformat()}', kind='strength',
                           title=plan['title'], started_at=datetime.combine(day, datetime.now().time()) if day == date.today()
                           else datetime.combine(day, datetime.min.time()).replace(hour=12))
        db.session.add(w)
    w.sets_json = json.dumps(sets)
    w.duration_min = int(data.get('minutes') or w.duration_min or 0)
    db.session.commit()
    return jsonify({'ok': True, 'workout_id': w.id, 'sets': len(sets)})


@main_bp.route('/api/fitness/program/swap', methods=['POST'])
def api_fitness_program_swap():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    row = program_row(member)
    if not row:
        return jsonify({'ok': False, 'error': 'No plan yet.'}), 404
    program = _body(row)
    name = str(data.get('name') or '').strip()
    to = str(data.get('to') or '').strip()
    if to not in tp.swap_options(program, name):
        ok, why = tp.allowed(program, to)
        return jsonify({'ok': False, 'error': why or f'{to} isn’t a like-for-like swap for {name}.'}), 400
    if data.get('permanent'):
        program.setdefault('swaps', {})[name] = to
        if data.get('avoid'):                              # "it bothers my back": never again
            avoid = program.setdefault('rules', {}).setdefault('avoid', [])
            if name not in avoid:
                avoid.append(name)
    else:
        day = str(data.get('date') or date.today().isoformat())[:10]
        program.setdefault('day_swaps', {}).setdefault(day, {})[name] = to
    _save(row, program)
    return jsonify({'ok': True})


@main_bp.route('/api/fitness/program/weighin', methods=['POST'])
def api_fitness_program_weighin():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    today = date.today()

    def num(key, low, high):
        try:
            v = float(data.get(key))
        except (TypeError, ValueError):
            return None
        return v if low <= v <= high else None

    weight, waist, hips = num('weight_lb', 60, 600), num('waist_in', 15, 80), num('hips_in', 15, 90)
    if weight is None and waist is None and hips is None:
        return jsonify({'ok': False, 'error': 'Enter your weight or a measurement.'}), 400
    if weight is not None:
        row = FitnessWeight.query.filter_by(member_name=member, day=today, source='manual').first()
        if row is None:
            row = FitnessWeight(member_name=member, day=today, source='manual', kg=0)
            db.session.add(row)
        row.kg = round(weight * LB, 2)
    for kind, value in (('waist_cm', waist), ('hips_cm', hips)):
        if value is None:
            continue
        m = FitnessMeasure.query.filter_by(member_name=member, day=today, kind=kind, source='manual').first()
        if m is None:
            m = FitnessMeasure(member_name=member, day=today, kind=kind, source='manual', value=0)
            db.session.add(m)
        m.value = round(value * CM_PER_IN, 1)
    db.session.commit()
    return jsonify({'ok': True})


@main_bp.route('/api/fitness/program/week')
def api_fitness_program_week():
    """The Monday summary, filled in from what was logged: sessions, walks, steps."""
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    row = program_row(member)
    program = _body(row) if row else {}
    today = date.today()
    start = today - timedelta(days=7)
    days = [_day(program, start + timedelta(days=i)) for i in range(7)] if row else []
    logged, walks = _logged(member, start), _walks(member, start)
    steps = [d.steps for d in FitnessDay.query.filter(FitnessDay.member_name == member, FitnessDay.day >= start, FitnessDay.day < today).all() if d.steps]
    photos = FitnessPhoto.query.filter(FitnessPhoto.member_name == member, FitnessPhoto.created_at >= datetime.combine(today, datetime.min.time())).count()
    return jsonify({'ok': True, 'strength_done': sum(1 for d in days if d['kind'] == 'strength' and d['date'] in logged),
                    'strength_planned': sum(1 for d in days if d['kind'] == 'strength'),
                    'cardio_done': sum(1 for d in days if d['kind'] == 'cardio' and d['date'] in walks),
                    'cardio_planned': sum(1 for d in days if d['kind'] == 'cardio'),
                    'avg_steps': round(sum(steps) / len(steps)) if steps else None, 'photos_today': photos,
                    'daily': [{'label': c['label'], 'done': sum(1 for d in days if c['key'] in ((program.get('checks') or {}).get(d['date']) or [])),
                               'days': len(days)} for c in (days[0].get('daily') or [])] if days else []})


@main_bp.route('/api/fitness/program/block', methods=['POST'])
def api_fitness_program_block():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    row = program_row(member)
    if not row:
        return jsonify({'ok': False, 'error': 'No plan yet.'}), 404
    program = _body(row)
    block = data.get('block') if isinstance(data.get('block'), dict) else {}
    problems = tp.validate_block(program, block)
    if problems:
        return jsonify({'ok': False, 'error': 'That block breaks the plan’s rules.', 'problems': problems}), 400
    blocks = [b for b in program.get('blocks') or [] if b.get('starts') != block.get('starts')]
    blocks.append(block)
    program['blocks'] = sorted(blocks, key=lambda b: b.get('starts', ''))
    _save(row, program)
    return jsonify({'ok': True})


@main_bp.route('/api/fitness/program/check', methods=['POST'])
def api_fitness_program_check():
    """Tick a daily habit (the morning dog walk) on or off for a date, today or the past week."""
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    row = program_row(member)
    if not row:
        return jsonify({'ok': False, 'error': 'No plan yet.'}), 404
    program = _body(row)
    keys = {str(d.get('key')) for d in program.get('daily') or []}
    key = str(data.get('key') or '')
    if key not in keys:
        return jsonify({'ok': False, 'error': 'That isn’t one of your daily checks.'}), 400
    try:
        day = date.fromisoformat(str(data.get('date') or date.today().isoformat())[:10])
    except ValueError:
        return jsonify({'ok': False, 'error': 'Bad date.'}), 400
    if not date.today() - timedelta(days=14) <= day <= date.today():
        return jsonify({'ok': False, 'error': 'Only today and the last two weeks can be ticked.'}), 400
    checks = program.setdefault('checks', {})
    done = set(checks.get(day.isoformat()) or [])
    (done.add if data.get('done', True) else done.discard)(key)
    if done:
        checks[day.isoformat()] = sorted(done)
    else:
        checks.pop(day.isoformat(), None)
    for old in [d for d in checks if d < (date.today() - timedelta(days=400)).isoformat()]:
        checks.pop(old, None)                                # a year of history is plenty
    _save(row, program)
    return jsonify({'ok': True, 'date': day.isoformat(), 'checked': sorted(done)})


@main_bp.route('/api/fitness/program/meals')
def api_fitness_program_meals():
    """The meal plan that comes with the program, and which food habit this week is about."""
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    row = program_row(member)
    meals = (_body(row) or {}).get('meals') if row else None
    if not meals:
        return jsonify({'ok': True, 'meals': None})
    program = _body(row)
    first = (program.get('blocks') or [{}])[0]
    try:
        week = max(1, (date.today() - date.fromisoformat(first.get('starts', ''))).days // 7 + 1)
    except ValueError:
        week = 1
    habit = None
    for h in meals.get('habits') or []:
        if int(h.get('from_week') or 1) <= week:
            habit = h
    return jsonify({'ok': True, 'meals': meals, 'program_week': week, 'habit': habit})
