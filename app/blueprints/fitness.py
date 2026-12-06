"""Fitness: health profile, dashboard data, workouts, custom workouts, goals,
motivation wall, wger, the Galaxy Watch sync, and Coach Mavae.

Privacy: health data is personal. You see your own; grown-ups can also open their
kids' pages; nobody opens another adult's. Kids get no calorie targets or weight goals.
"""
from __future__ import annotations

import hashlib
import json
import os
import secrets
import uuid
from datetime import date, datetime, timedelta

import requests
from flask import current_app, jsonify, render_template, request, send_from_directory, session

from . import main_bp
from .. import db
from ..models import (FamilyMember, FitnessDay, FitnessGoal, FitnessHousehold, FitnessPhoto, FitnessPlan, FitnessProfile,
                      FitnessRoutine, FitnessWeight, FitnessWorkout)
from ..security import sanitize_text
from ..services import fitness_math as fm
from ..services import wger_client

KINDS = {'strength', 'hiit', 'cardio', 'mobility', 'sport', 'running', 'walking', 'cycling', 'swimming', 'yoga',
         'hiking', 'soccer', 'basketball', 'other'}
ACTIVITY_LEVELS = set(fm.ACTIVITY)
GOALS = set(fm.GOAL_LABELS)
DIETS = {'balanced', 'vegetarian', 'vegan', 'pescatarian', 'low_carb', 'halal'}
PHOTO_TYPES = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}

# Original lines (ours, free to use), one a day.
QUOTES = [
    'You don’t have to feel like it. You just have to start. The feeling shows up halfway through.',
    'Strong is built one boring rep at a time.',
    'The hardest lift of the day is getting off the couch. You already did it.',
    'Progress hides in the days you almost skipped.',
    'Sweat now, swagger later.',
    'Your body keeps the score of every workout. Make today’s count.',
    'Slow progress is still progress. Stopping is the only way to lose.',
    'Train like your future self is watching. They are.',
    'Discipline is just remembering what you want.',
    'Ten minutes beats zero minutes every single time.',
    'Rest is part of the plan, not a break from it.',
    'You won’t always be motivated. Be consistent instead.',
    'Fall in love with showing up. Results are just the receipts.',
    'Every rep is a vote for the person you’re becoming.',
    'It never gets easier. You get stronger.',
    'Make the comeback stronger than the setback.',
]
KID_QUOTES = [
    'Every time you play hard, your heart gets stronger!',
    'Champions practice even when nobody is watching.',
    'Run, jump, climb: your body loves to move!',
    'Try your best, have fun, and high-five your team.',
    'Being brave means trying the hard thing again.',
]


# ---------------------------------------------------------------- who
def _viewer() -> str:
    return sanitize_text(session.get('current_member') or '').strip()


def _is_child(name: str) -> bool:
    from ..services import gold_stars as gs
    return bool(gs.resolve_child(name))


def _grownup(name: str) -> bool:
    from .mavae import _rank
    return _rank(name) >= 2


def _whose(requested: str | None) -> tuple[str | None, tuple | None]:
    viewer = _viewer()
    if not viewer:
        return None, (jsonify({'ok': False, 'error': 'Please sign in'}), 401)
    wanted = sanitize_text(requested or '').strip()[:128]
    if not wanted or wanted.lower() == viewer.lower():
        return viewer, None
    row = FamilyMember.query.filter(db.func.lower(FamilyMember.name) == wanted.lower()).first()
    if row and _is_child(row.name) and _grownup(viewer):
        return row.name, None
    return None, (jsonify({'ok': False, 'error': "You can only see your own fitness (and your kids')."}), 403)


def _members_for(viewer: str) -> list[str]:
    names = [viewer]
    if _grownup(viewer):
        from ..services import gold_stars as gs
        names += [c for c in gs.children() if c.lower() != viewer.lower()]
    return names


# ---------------------------------------------------------------- profile
def _profile(member: str, create: bool = False) -> FitnessProfile | None:
    row = FitnessProfile.query.filter_by(member_name=member).first()
    if row is None and create:
        row = FitnessProfile(member_name=member, units='imperial')
        fam = FamilyMember.query.filter_by(name=member).first()
        if fam and fam.birthday:
            row.birth_date = fam.birthday
        db.session.add(row)
    return row


def _parq(row) -> dict:
    try:
        data = json.loads(row.parq_json or '{}') if row else {}
        return {str(k): bool(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _pdict(row: FitnessProfile | None) -> dict:
    if row is None:
        return {}
    return {
        'birth_date': row.birth_date, 'sex': row.sex, 'height_cm': row.height_cm, 'weight_kg': row.weight_kg,
        'body_fat': row.body_fat, 'activity_level': row.activity_level, 'goal': row.goal, 'goal_weight_kg': row.goal_weight_kg,
        'parq': _parq(row), 'meals_per_day': row.meals_per_day,
    }


def _minor(member: str, row: FitnessProfile | None) -> bool:
    return fm.is_minor(row.birth_date if row else None, _is_child(member))


def _num(v, lo, hi):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if lo <= x <= hi else None


def _date(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _apply_profile(row: FitnessProfile, data: dict, minor: bool) -> None:
    row.birth_date = _date(data.get('birth_date')) or row.birth_date
    if data.get('sex') in {'male', 'female'}:
        row.sex = data['sex']
    if data.get('units') in {'imperial', 'metric'}:
        row.units = data['units']
    row.height_cm = _num(data.get('height_cm'), 80, 250) or row.height_cm
    w = _num(data.get('weight_kg'), 15, 350)
    if w:
        row.weight_kg = w
    row.body_fat = _num(data.get('body_fat'), 3, 60)
    if data.get('activity_level') in ACTIVITY_LEVELS:
        row.activity_level = data['activity_level']
    goal = data.get('goal')
    if goal in GOALS and (not minor or goal in fm.KID_GOALS):
        row.goal = goal
    elif minor and row.goal not in fm.KID_GOALS:
        row.goal = 'health'
    row.goal_weight_kg = None if minor else _num(data.get('goal_weight_kg'), 30, 300)
    row.goal_date = _date(data.get('goal_date'))
    row.sport = sanitize_text(str(data.get('sport') or ''))[:80]
    if data.get('experience') in {'new', 'some', 'regular', 'advanced'}:
        row.experience = data['experience']
    row.days_per_week = int(_num(data.get('days_per_week'), 1, 7) or row.days_per_week or 3)
    row.session_minutes = int(_num(data.get('session_minutes'), 10, 180) or row.session_minutes or 45)
    row.equipment = sanitize_text(str(data.get('equipment') or ''))[:300]
    parq = data.get('parq') if isinstance(data.get('parq'), dict) else {}
    row.parq_json = json.dumps({str(k)[:3]: bool(v) for k, v in list(parq.items())[:12]})
    row.injuries = sanitize_text(str(data.get('injuries') or ''))[:1000]
    row.conditions = sanitize_text(str(data.get('conditions') or ''))[:1000]
    if data.get('diet') in DIETS:
        row.diet = data['diet']
    row.allergies = sanitize_text(str(data.get('allergies') or ''))[:300]
    row.meals_per_day = int(_num(data.get('meals_per_day'), 1, 6) or 3)


def _complete(row: FitnessProfile | None) -> bool:
    return bool(row and row.birth_date and row.sex and row.height_cm and row.weight_kg)


def _avg_active(member: str) -> float | None:
    since = date.today() - timedelta(days=21)
    rows = FitnessDay.query.filter(FitnessDay.member_name == member, FitnessDay.day >= since,
                                   FitnessDay.day < date.today(), FitnessDay.active_kcal.isnot(None)).all()
    return sum(r.active_kcal for r in rows) / len(rows) if len(rows) >= 14 else None


def _numbers(member: str, row: FitnessProfile | None) -> dict:
    return fm.targets(_pdict(row), minor=_minor(member, row), avg_active_kcal=_avg_active(member))


def _profile_json(member: str, row: FitnessProfile | None) -> dict:
    minor = _minor(member, row)
    nums = _numbers(member, row)
    goal = (row.goal if row else None) or 'health'
    label = fm.GOAL_LABELS.get(goal, '')
    if row and goal == 'lose_fat' and row.goal_weight_kg and row.weight_kg and not minor:
        lbs = (row.weight_kg - row.goal_weight_kg) * 2.20462
        if lbs > 0:
            label = f'Lose {lbs:.0f} lb' + (f" by {row.goal_date.strftime('%B')}" if row.goal_date else '')
    if row and goal == 'sport' and row.sport:
        label = f'{row.sport.title()} training'
    out = {
        'complete': _complete(row), 'minor': minor, 'units': (row.units if row else None) or 'imperial',
        'goal': goal, 'goal_label': label, 'bmr': nums['bmr'], 'bmr_method': nums['bmr_method'], 'tdee': nums['tdee'],
        'target_kcal': nums['target_kcal'], 'protein_g': nums['protein_g'], 'hands': nums['hands'],
    }
    if row:
        out.update({
            'birth_date': row.birth_date.isoformat() if row.birth_date else '', 'sex': row.sex or '', 'height_cm': row.height_cm,
            'weight_kg': row.weight_kg, 'body_fat': row.body_fat, 'activity_level': row.activity_level, 'goal_weight_kg': row.goal_weight_kg,
            'goal_date': row.goal_date.isoformat() if row.goal_date else '', 'sport': row.sport or '', 'experience': row.experience,
            'days_per_week': row.days_per_week, 'session_minutes': row.session_minutes, 'equipment': row.equipment or '',
            'parq': _parq(row), 'injuries': row.injuries or '', 'conditions': row.conditions or '', 'diet': row.diet,
            'allergies': row.allergies or '', 'meals_per_day': row.meals_per_day,
        })
    return out


# ---------------------------------------------------------------- pages
@main_bp.route('/fitness')
def fitness_page():
    return render_template('fitness.html')


@main_bp.route('/api/fitness/profile', methods=['GET', 'POST'])
def api_fitness_profile():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member') or request.args.get('member'))
    if denied:
        return denied
    if request.method == 'GET':
        return jsonify({'ok': True, 'profile': _profile_json(member, _profile(member))})
    row = _profile(member, create=True)
    _apply_profile(row, data, _minor(member, row))
    if row.weight_kg:
        _upsert_weight(member, date.today(), row.weight_kg, 'profile')
    db.session.commit()
    return jsonify({'ok': True, 'profile': _profile_json(member, row)})


@main_bp.route('/api/fitness/profile/preview', methods=['POST'])
def api_fitness_profile_preview():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    row = FitnessProfile(member_name=member)
    existing = _profile(member)
    if existing and existing.birth_date:
        row.birth_date = existing.birth_date
    _apply_profile(row, data, _minor(member, row))
    nums = fm.targets(_pdict(row), minor=_minor(member, row), avg_active_kcal=_avg_active(member))
    return jsonify({'ok': True, 'numbers': nums | {'age': nums['age']}})


# ---------------------------------------------------------------- weight
def _upsert_weight(member: str, day: date, kg: float, source: str, body_fat=None) -> None:
    row = FitnessWeight.query.filter_by(member_name=member, day=day, source=source).first()
    if row is None:
        row = FitnessWeight(member_name=member, day=day, source=source, kg=kg)
        db.session.add(row)
    row.kg = kg
    if body_fat:
        row.body_fat = body_fat


@main_bp.route('/api/fitness/weight', methods=['POST'])
def api_fitness_weight():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    if _minor(member, _profile(member)):
        return jsonify({'ok': False, 'error': "Kids don't track weight here: growing is the goal!"}), 400
    kg = _num(data.get('kg'), 15, 350)
    if not kg:
        return jsonify({'ok': False, 'error': 'That weight looks off. Try again?'}), 400
    day = _date(data.get('day')) or date.today()
    _upsert_weight(member, day, kg, 'manual')
    row = _profile(member, create=True)
    if day >= date.today() - timedelta(days=1):
        row.weight_kg = kg
    db.session.commit()
    _wger_async(member, lambda url, key: wger_client.push_weight(url, key, day, kg))
    return jsonify({'ok': True})


# ---------------------------------------------------------------- workouts
def _workout_json(w: FitnessWorkout) -> dict:
    return {'id': w.id, 'source': w.source, 'kind': w.kind, 'title': w.title, 'started_at': w.started_at.isoformat() if w.started_at else None,
            'duration_min': w.duration_min, 'calories': round(w.calories) if w.calories else None, 'avg_hr': w.avg_hr,
            'distance_m': w.distance_m, 'rpe': w.rpe, 'notes': w.notes or '', 'sets': json.loads(w.sets_json or '[]')}


@main_bp.route('/api/fitness/workouts', methods=['GET', 'POST'])
def api_fitness_workouts():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member') or request.args.get('member'))
    if denied:
        return denied
    if request.method == 'GET':
        rows = FitnessWorkout.query.filter_by(member_name=member).order_by(FitnessWorkout.started_at.desc()).limit(100).all()
        return jsonify({'ok': True, 'workouts': [_workout_json(w) for w in rows]})
    title = sanitize_text(str(data.get('title') or 'Workout')).strip()[:160] or 'Workout'
    kind = data.get('kind') if data.get('kind') in KINDS else 'strength'
    try:
        started = datetime.fromisoformat(str(data.get('started_at')).replace('Z', '+00:00')).replace(tzinfo=None)
    except (TypeError, ValueError):
        started = datetime.now()
    minutes = int(_num(data.get('duration_min'), 1, 600) or 30)
    sets = []
    for s in (data.get('sets') or [])[:200]:
        if not isinstance(s, dict):
            continue
        sets.append({'exercise': sanitize_text(str(s.get('exercise') or ''))[:100], 'wger_id': int(s['wger_id']) if str(s.get('wger_id') or '').isdigit() else None,
                     'reps': int(_num(s.get('reps'), 0, 500) or 0) or None, 'weight_kg': _num(s.get('weight_kg'), 0, 500)})
    prof = _profile(member)
    kcal = _num(data.get('calories'), 0, 5000) or fm.workout_kcal(kind, minutes, prof.weight_kg if prof else None)
    w = FitnessWorkout(member_name=member, source='manual', kind=kind, title=title, started_at=started, duration_min=minutes,
                       calories=kcal, sets_json=json.dumps(sets), rpe=int(_num(data.get('rpe'), 1, 10) or 0) or None,
                       notes=sanitize_text(str(data.get('notes') or ''))[:500])
    db.session.add(w)
    db.session.commit()
    wid = w.id

    def push(url, key):
        sid = wger_client.push_workout(url, key, started=started, minutes=minutes, notes=f'{title}. {w.notes or ""}'.strip(), rpe=w.rpe, sets=sets)
        if sid:
            row = db.session.get(FitnessWorkout, wid)
            if row:
                row.wger_session_id = sid
                db.session.commit()
    _wger_async(member, push)
    done = len(sets)
    return jsonify({'ok': True, 'workout': _workout_json(w),
                    'message': f'Saved! {done} sets in {minutes} minutes. That’s how it’s done 🔥' if done else 'Workout saved. Nice work! 🔥'})


@main_bp.route('/api/fitness/workouts/<int:wid>/delete', methods=['POST'])
def api_fitness_workout_delete(wid: int):
    w = db.session.get(FitnessWorkout, wid)
    member, denied = _whose(w.member_name if w else None)
    if denied or not w:
        return denied or (jsonify({'ok': False, 'error': 'Not found'}), 404)
    db.session.delete(w)
    db.session.commit()
    return jsonify({'ok': True})


# ---------------------------------------------------------------- custom workouts
def _routine_json(r: FitnessRoutine) -> dict:
    return {'id': r.id, 'name': r.name, 'kind': r.kind, 'days': r.days or '', 'made_by': r.made_by,
            'exercises': json.loads(r.exercises_json or '[]')}


def _clean_exercises(items) -> list[dict]:
    out = []
    for x in (items or [])[:40]:
        if not isinstance(x, dict) or not str(x.get('name') or '').strip():
            continue
        out.append({'name': sanitize_text(str(x['name'])).strip()[:100],
                    'wger_id': int(x['wger_id']) if str(x.get('wger_id') or '').isdigit() else None,
                    'muscles': sanitize_text(str(x.get('muscles') or ''))[:80],
                    'sets': int(_num(x.get('sets'), 1, 20) or 3), 'reps': sanitize_text(str(x.get('reps') or '10'))[:20],
                    'load': sanitize_text(str(x.get('load') or ''))[:20], 'rest_s': int(_num(x.get('rest_s'), 0, 600) or 60),
                    'tempo': sanitize_text(str(x.get('tempo') or ''))[:12], 'note': sanitize_text(str(x.get('note') or ''))[:120]})
    return out


@main_bp.route('/api/fitness/routines', methods=['GET', 'POST'])
def api_fitness_routines():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member') or request.args.get('member'))
    if denied:
        return denied
    if request.method == 'GET':
        rows = FitnessRoutine.query.filter_by(member_name=member).order_by(FitnessRoutine.updated_at.desc()).all()
        return jsonify({'ok': True, 'routines': [_routine_json(r) for r in rows]})
    name = sanitize_text(str(data.get('name') or '')).strip()[:120]
    exercises = _clean_exercises(data.get('exercises'))
    if not name:
        return jsonify({'ok': False, 'error': 'Give your workout a name.'}), 400
    if not exercises:
        return jsonify({'ok': False, 'error': 'Add at least one exercise.'}), 400
    row = None
    if str(data.get('id') or '').isdigit():
        row = FitnessRoutine.query.filter_by(id=int(data['id']), member_name=member).first()
    if row is None:
        row = FitnessRoutine(member_name=member, made_by='me')
        db.session.add(row)
    row.name, row.kind = name, data.get('kind') if data.get('kind') in KINDS else 'strength'
    row.days = sanitize_text(str(data.get('days') or ''))[:60]
    row.exercises_json = json.dumps(exercises)
    db.session.commit()
    return jsonify({'ok': True, 'routine': _routine_json(row)})


@main_bp.route('/api/fitness/routines/<int:rid>/delete', methods=['POST'])
def api_fitness_routine_delete(rid: int):
    r = db.session.get(FitnessRoutine, rid)
    member, denied = _whose(r.member_name if r else None)
    if denied or not r:
        return denied or (jsonify({'ok': False, 'error': 'Not found'}), 404)
    db.session.delete(r)
    db.session.commit()
    return jsonify({'ok': True})


@main_bp.route('/api/fitness/exercises')
def api_fitness_exercises():
    member, denied = _whose(None)
    if denied:
        return denied
    url, key = _wger_creds(member)
    if not key:
        url, key = _household_creds()
    return jsonify({'ok': True, 'exercises': wger_client.search_exercises(request.args.get('q', ''), url, key)})


# ---------------------------------------------------------------- goals
def _goal_json(g: FitnessGoal) -> dict:
    progress = 0.0
    if g.target_value is not None and g.start_value is not None and g.current_value is not None and g.target_value != g.start_value:
        progress = (g.current_value - g.start_value) / (g.target_value - g.start_value)
    elif g.done:
        progress = 1.0
    return {'id': g.id, 'kind': g.kind, 'title': g.title, 'unit': g.unit, 'start': g.start_value, 'current': g.current_value,
            'target': g.target_value, 'due': g.due.isoformat() if g.due else None, 'status': g.status or '',
            'progress': max(0.0, min(1.0, progress)), 'done': g.done}


@main_bp.route('/api/fitness/goals', methods=['GET', 'POST'])
def api_fitness_goals():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member') or request.args.get('member'))
    if denied:
        return denied
    if request.method == 'GET':
        return jsonify({'ok': True, 'goals': [_goal_json(g) for g in FitnessGoal.query.filter_by(member_name=member, done=False).all()]})
    goal = _save_goal(member, data)
    if isinstance(goal, str):
        return jsonify({'ok': False, 'error': goal}), 400
    db.session.commit()
    return jsonify({'ok': True, 'goal': _goal_json(goal)})


def _save_goal(member: str, data: dict):
    title = sanitize_text(str(data.get('title') or '')).strip()[:160]
    if not title:
        return 'Give the goal a name.'
    kind = data.get('kind') if data.get('kind') in {'weight', 'run', 'sport', 'habit', 'custom'} else 'custom'
    if kind == 'weight' and _minor(member, _profile(member)):
        return "Kids don't get weight goals here. How about a skill or sport goal?"
    g = None
    if str(data.get('id') or '').isdigit():
        g = FitnessGoal.query.filter_by(id=int(data['id']), member_name=member).first()
    if g is None:
        g = FitnessGoal(member_name=member)
        db.session.add(g)
    g.title, g.kind = title, kind
    g.unit = sanitize_text(str(data.get('unit') or ''))[:16]
    g.start_value = _num(data.get('start'), -1e6, 1e6)
    g.current_value = _num(data.get('current'), -1e6, 1e6) if data.get('current') is not None else g.start_value
    g.target_value = _num(data.get('target'), -1e6, 1e6)
    g.due = _date(data.get('due'))
    g.status = sanitize_text(str(data.get('status') or ''))[:80]
    g.done = bool(data.get('done'))
    return g


# ---------------------------------------------------------------- motivation wall
def _photo_dir() -> str:
    base = current_app.config.get('UPLOAD_FOLDER') or os.path.join(current_app.root_path, '..', 'uploads')
    path = os.path.join(base, 'fitness')
    os.makedirs(path, exist_ok=True)
    return path


@main_bp.route('/api/fitness/photos', methods=['POST'])
def api_fitness_photo_add():
    member, denied = _whose(request.form.get('member'))
    if denied:
        return denied
    f = request.files.get('photo')
    ext = os.path.splitext((f.filename if f else '') or '')[1].lower()
    if not f or ext not in PHOTO_TYPES:
        return jsonify({'ok': False, 'error': 'Pick a photo (jpg, png, webp or gif).'}), 400
    f.stream.seek(0, os.SEEK_END)
    size = f.stream.tell()
    f.stream.seek(0)
    if size > 15 * 1024 * 1024:
        return jsonify({'ok': False, 'error': 'That photo is too big (15 MB max).'}), 400
    name = f'{uuid.uuid4().hex}{ext}'
    f.save(os.path.join(_photo_dir(), name))
    db.session.add(FitnessPhoto(member_name=member, filename=name, caption=sanitize_text(request.form.get('caption') or '')[:120]))
    db.session.commit()
    return jsonify({'ok': True})


@main_bp.route('/api/fitness/photos/<int:pid>/delete', methods=['POST'])
def api_fitness_photo_delete(pid: int):
    p = db.session.get(FitnessPhoto, pid)
    member, denied = _whose(p.member_name if p else None)
    if denied or not p:
        return denied or (jsonify({'ok': False, 'error': 'Not found'}), 404)
    try:
        os.remove(os.path.join(_photo_dir(), p.filename))
    except OSError:
        pass
    db.session.delete(p)
    db.session.commit()
    return jsonify({'ok': True})


@main_bp.route('/fitness/photo/<int:pid>')
def fitness_photo(pid: int):
    p = db.session.get(FitnessPhoto, pid)
    # Wall photos are the family's own pictures: anyone signed in to the household may see them.
    if not p or not _viewer():
        return ('', 404)
    return send_from_directory(_photo_dir(), p.filename, max_age=86400)


# ---------------------------------------------------------------- wger + watch settings
def _cipher():
    from .communication import _chat_cipher
    return _chat_cipher()


def _wger_creds(member: str) -> tuple[str | None, str | None]:
    row = _profile(member)
    if not row or not row.wger_url or not row.wger_key_enc:
        return None, None
    try:
        return row.wger_url, _cipher().decrypt(row.wger_key_enc.encode()).decode()
    except Exception:
        return row.wger_url, None


def _wger_async(member: str, job) -> None:
    """Copy something to wger in the background; never slow down or fail the Hub."""
    url, key = _wger_creds(member)
    if not url or not key:
        return
    app = current_app._get_current_object()
    if app.config.get('TESTING'):
        try:
            job(url, key)
        except Exception:
            pass
        return
    import threading

    def run():
        with app.app_context():
            try:
                job(url, key)
            except Exception:
                current_app.logger.info('wger copy failed', exc_info=True)
    threading.Thread(target=run, daemon=True).start()


@main_bp.route('/api/fitness/settings', methods=['GET', 'POST'])
def api_fitness_settings():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(None)
    if denied:
        return denied
    row = _profile(member, create=request.method == 'POST')
    if request.method == 'POST':
        action = data.get('action')
        if action == 'wger_link':
            url = str(data.get('wger_url') or '').strip()
            key = str(data.get('wger_key') or '').strip()
            if not key or len(key) > 200:
                return jsonify({'ok': False, 'error': 'Paste your wger API key (wger → Settings → API key).'}), 400
            checked = wger_client.check(url, key)
            if not checked['ok']:
                return jsonify(checked), 400
            row.wger_url = url.rstrip('/')
            row.wger_key_enc = _cipher().encrypt(key.encode()).decode()
            db.session.commit()
            return jsonify({'ok': True, 'message': f"Linked to wger{(' as ' + checked['username']) if checked.get('username') else ''}."} | _settings_json(row))
        if action == 'wger_unlink':
            row.wger_url = None
            row.wger_key_enc = None
            db.session.commit()
            return jsonify({'ok': True} | _settings_json(row))
        if action == 'watch_token':
            token = 'mvh_' + secrets.token_urlsafe(30)
            row.sync_token_hash = hashlib.sha256(token.encode()).hexdigest()
            row.sync_token_hint = token[-4:]
            db.session.commit()
            return jsonify({'ok': True, 'token': token, 'sync_url': request.host_url.rstrip('/') + '/api/health-sync',
                            'message': 'Copy this into the Mavae Health app now. It won’t be shown again.'} | _settings_json(row))
        if action == 'watch_revoke':
            row.sync_token_hash = None
            row.sync_token_hint = None
            db.session.commit()
            return jsonify({'ok': True} | _settings_json(row))
        if action == 'step_goal':
            row.step_goal = int(_num(data.get('step_goal'), 1000, 50000) or 8000)
            db.session.commit()
            return jsonify({'ok': True} | _settings_json(row))
        return jsonify({'ok': False, 'error': 'Unknown action'}), 400
    return jsonify({'ok': True} | _settings_json(row))


def _settings_json(row: FitnessProfile | None) -> dict:
    house = FitnessHousehold.query.first()
    return {'wger': {'linked': bool(row and row.wger_key_enc), 'url': (row.wger_url if row else '') or '',
                     'username': (row.wger_username if row else '') or '', 'family': bool(house and house.admin_key_enc)},
            'is_admin': _is_admin(_viewer()),
            'watch': {'linked': bool(row and row.sync_token_hash), 'hint': (row.sync_token_hint if row else '') or '',
                      'last_sync': row.last_watch_sync.isoformat() if row and row.last_watch_sync else None},
            'step_goal': (row.step_goal if row else None) or 8000}


# ---------------------------------------------------------------- the family's wger (set up once by an admin)
def _is_admin(name: str) -> bool:
    from ..permissions import is_admin_name
    return bool(name and is_admin_name(name))


def _household_creds() -> tuple[str | None, str | None]:
    house = FitnessHousehold.query.first()
    if not house or not house.wger_url or not house.admin_key_enc:
        return None, None
    try:
        return house.wger_url, _cipher().decrypt(house.admin_key_enc.encode()).decode()
    except Exception:
        return house.wger_url, None


def _family_members() -> list[FamilyMember]:
    from ..permissions import is_system_account
    rows = FamilyMember.query.order_by(FamilyMember.added_at).all()
    return [m for m in rows if not is_system_account(m.name) and (m.access_tier or 'immediate') != 'extended']


def _wger_username(name: str, taken: set) -> str:
    import re as _re
    base = _re.sub(r'[^a-z0-9]+', '', name.lower())[:20] or 'member'
    for candidate in [base, f'{base}.hub', *(f'{base}{n}' for n in range(2, 20))]:
        if candidate not in taken:
            return candidate
    return f'{base}{secrets.randbelow(10000)}'


def _family_json() -> dict:
    house = FitnessHousehold.query.first()
    people = []
    for m in _family_members():
        row = _profile(m.name)
        people.append({'name': m.name, 'linked': bool(row and row.wger_key_enc), 'username': (row.wger_username if row else '') or '',
                       'child': _is_child(m.name)})
    return {'ok': True, 'url': (house.wger_url if house else '') or '', 'admin_username': (house.admin_username if house else '') or '',
            'ready': bool(house and house.admin_key_enc), 'people': people}


@main_bp.route('/api/fitness/family-wger', methods=['GET', 'POST'])
def api_fitness_family_wger():
    viewer = _viewer()
    if not _is_admin(viewer):
        return jsonify({'ok': False, 'error': 'Only an admin can set up the family wger.'}), 403
    if request.method == 'GET':
        return jsonify(_family_json())
    data = request.get_json(silent=True) or {}
    action = data.get('action')
    house = FitnessHousehold.query.first()
    if action == 'save':
        url = str(data.get('wger_url') or '').strip().rstrip('/')
        key = str(data.get('admin_key') or '').strip()
        if not key and house and house.admin_key_enc and url:
            key = _household_creds()[1] or ''
        checked = wger_client.check(url, key)
        if not checked['ok']:
            return jsonify(checked), 400
        if not house:
            house = FitnessHousehold()
            db.session.add(house)
        house.wger_url, house.admin_key_enc = url, _cipher().encrypt(key.encode()).decode()
        house.admin_username, house.updated_by = checked.get('username') or '', viewer
        # the admin's own account is the family key's account
        mine = _profile(viewer, create=True)
        if not mine.wger_key_enc:
            mine.wger_url, mine.wger_key_enc, mine.wger_username = url, house.admin_key_enc, house.admin_username
        db.session.commit()
        return jsonify(_family_json() | {'message': f"Family wger saved{(' (signed in as ' + house.admin_username + ')') if house.admin_username else ''}."})
    url, admin_key = _household_creds()
    if not url or not admin_key:
        return jsonify({'ok': False, 'error': 'Save the family wger address and admin key first.'}), 400
    if action == 'connect_all':
        made, problems = [], []
        taken = {(p.wger_username or '').lower() for p in FitnessProfile.query.all() if p.wger_username}
        for m in _family_members():
            row = _profile(m.name, create=True)
            if row.wger_key_enc:
                continue
            email = (m.email or '').strip().lower() or None
            last = {}
            for _ in range(3):
                username = _wger_username(m.name, taken)
                taken.add(username)
                last = wger_client.register_user(url, admin_key, username, email or f'{username}@homehub.local', secrets.token_urlsafe(18))
                if last.get('ok') or not last.get('taken'):
                    break
            if last.get('ok'):
                row.wger_url, row.wger_username = url, username
                row.wger_key_enc = _cipher().encrypt(last['token'].encode()).decode()
                made.append(m.name)
            else:
                problems.append(f"{m.name}: {last.get('error') or 'did not work'}")
        db.session.commit()
        msg = (f"Connected {', '.join(made)}." if made else 'Everyone was already connected.') + (f" Problems: {'; '.join(problems)}" if problems else '')
        return jsonify(_family_json() | {'message': msg, 'problems': problems})
    if action == 'link_member':
        name = sanitize_text(str(data.get('member') or '')).strip()
        member = next((m for m in _family_members() if m.name.lower() == name.lower()), None)
        key = str(data.get('key') or '').strip()
        if not member or not key:
            return jsonify({'ok': False, 'error': 'Pick the person and paste their wger API key.'}), 400
        checked = wger_client.check(url, key)
        if not checked['ok']:
            return jsonify(checked), 400
        row = _profile(member.name, create=True)
        row.wger_url, row.wger_username = url, checked.get('username') or ''
        row.wger_key_enc = _cipher().encrypt(key.encode()).decode()
        db.session.commit()
        return jsonify(_family_json() | {'message': f'{member.name} is connected.'})
    if action == 'unlink_member':
        row = _profile(sanitize_text(str(data.get('member') or '')).strip())
        if row:
            row.wger_key_enc, row.wger_username = None, None
            db.session.commit()
        return jsonify(_family_json())
    return jsonify({'ok': False, 'error': 'Unknown action'}), 400


# ---------------------------------------------------------------- Galaxy Watch (Health Connect) sync
@main_bp.route('/api/health-sync', methods=['POST'])
def api_health_sync():
    """Called by the Mavae Health Android app. Safe to repeat: everything is matched by id or day."""
    auth = request.headers.get('Authorization', '')
    token = auth[7:].strip() if auth.lower().startswith('bearer ') else ''
    if not token.startswith('mvh_'):
        return jsonify({'ok': False, 'error': 'Missing sync token'}), 401
    row = FitnessProfile.query.filter_by(sync_token_hash=hashlib.sha256(token.encode()).hexdigest()).first()
    if not row:
        return jsonify({'ok': False, 'error': 'That sync token is not valid any more. Make a new one on the Fitness page.'}), 401
    member = row.member_name
    data = request.get_json(silent=True) or {}
    added = updated = 0
    for w in (data.get('workouts') or [])[:500]:
        if not isinstance(w, dict) or not w.get('id'):
            continue
        try:
            start = datetime.fromisoformat(str(w['start']).replace('Z', '+00:00'))
            end = datetime.fromisoformat(str(w.get('end') or w['start']).replace('Z', '+00:00'))
        except (KeyError, ValueError):
            continue
        local = start.astimezone().replace(tzinfo=None) if start.tzinfo else start
        ext = sanitize_text(str(w['id']))[:120]
        rec = FitnessWorkout.query.filter_by(member_name=member, source='watch', external_id=ext).first()
        if rec is None:
            rec = FitnessWorkout(member_name=member, source='watch', external_id=ext)
            db.session.add(rec)
            added += 1
        else:
            updated += 1
        kind = _watch_kind(str(w.get('type') or ''))
        rec.kind = kind
        rec.title = sanitize_text(str(w.get('title') or '')).strip()[:160] or _watch_title(kind, local)
        rec.started_at = local
        rec.duration_min = max(1, int((end - start).total_seconds() // 60))
        rec.calories = _num(w.get('calories'), 0, 10000)
        if rec.calories is None:
            rec.calories = fm.workout_kcal(kind, rec.duration_min, row.weight_kg)
        rec.distance_m = _num(w.get('distance_m'), 0, 1e6)
        rec.steps = int(_num(w.get('steps'), 0, 1e6) or 0) or None
        rec.avg_hr = int(_num(w.get('avg_hr'), 30, 230) or 0) or None
        rec.max_hr = int(_num(w.get('max_hr'), 30, 240) or 0) or None
    for d in (data.get('days') or [])[:400]:
        day = _date(d.get('date')) if isinstance(d, dict) else None
        if not day:
            continue
        rec = FitnessDay.query.filter_by(member_name=member, day=day).first()
        if rec is None:
            rec = FitnessDay(member_name=member, day=day)
            db.session.add(rec)
        for field, lo, hi in (('steps', 0, 200000), ('active_kcal', 0, 10000), ('resting_kcal', 0, 6000), ('active_min', 0, 1440),
                              ('resting_hr', 25, 150), ('sleep_min', 0, 1440), ('eaten_kcal', 0, 15000), ('protein_g', 0, 1000)):
            if field in d and d[field] is not None:
                v = _num(d[field], lo, hi)
                if v is not None:
                    setattr(rec, field, int(v) if field in {'steps', 'active_min', 'resting_hr', 'sleep_min'} else v)
    for wt in (data.get('weights') or [])[:400]:
        day = _date(wt.get('date')) if isinstance(wt, dict) else None
        kg = _num(wt.get('kg'), 15, 350) if isinstance(wt, dict) else None
        if day and kg:
            _upsert_weight(member, day, kg, 'watch', _num(wt.get('body_fat'), 3, 60))
            if day >= date.today() - timedelta(days=1):
                row.weight_kg = kg
    row.last_watch_sync = datetime.utcnow()
    db.session.commit()
    return jsonify({'ok': True, 'member': member, 'workouts_added': added, 'workouts_updated': updated})


_WATCH_KINDS = [('run', 'running'), ('walk', 'walking'), ('hik', 'hiking'), ('bik', 'cycling'), ('cycl', 'cycling'),
                ('swim', 'swimming'), ('yoga', 'yoga'), ('pilates', 'mobility'), ('stretch', 'mobility'),
                ('weight', 'strength'), ('strength', 'strength'), ('calisthen', 'strength'), ('hiit', 'hiit'),
                ('interval', 'hiit'), ('boot', 'hiit'), ('soccer', 'soccer'), ('football', 'soccer'), ('basketball', 'basketball'),
                ('tennis', 'sport'), ('volley', 'sport'), ('baseball', 'sport'), ('elliptic', 'cardio'), ('row', 'cardio'),
                ('stair', 'cardio'), ('danc', 'cardio')]


def _watch_kind(raw: str) -> str:
    low = raw.lower()
    for needle, kind in _WATCH_KINDS:
        if needle in low:
            return kind
    return 'other'


def _watch_title(kind: str, when: datetime) -> str:
    part = 'Morning' if when.hour < 12 else 'Afternoon' if when.hour < 17 else 'Evening'
    names = {'running': 'run', 'walking': 'walk', 'cycling': 'ride', 'swimming': 'swim', 'strength': 'strength workout',
             'hiit': 'HIIT', 'yoga': 'yoga', 'mobility': 'stretch', 'hiking': 'hike', 'soccer': 'soccer', 'basketball': 'basketball'}
    return f"{part} {names.get(kind, 'workout')}"


# ---------------------------------------------------------------- the dashboard
def _plan(member: str, kind: str) -> FitnessPlan | None:
    return FitnessPlan.query.filter_by(member_name=member, kind=kind, active=True).order_by(FitnessPlan.id.desc()).first()


DOW = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']


def _plan_today(p: FitnessPlan | None) -> dict | None:
    if not p:
        return None
    try:
        body = json.loads(p.body_json or '{}')
    except ValueError:
        return None
    start = p.starts_on or p.created_at.date()
    week = max(1, (date.today() - start).days // 7 + 1)
    today = DOW[date.today().weekday()]
    day = next((d for d in body.get('days') or [] if str(d.get('day', ''))[:3].title() == today), None)
    out = {'id': p.id, 'title': p.title, 'phase': p.phase or body.get('phase') or '', 'week': min(week, p.weeks or week),
           'of_weeks': p.weeks or 4, 'today': None, 'rest_day': day is None}
    if day:
        out['today'] = {'title': day.get('title') or 'Workout', 'focus': day.get('focus') or '', 'minutes': day.get('minutes') or 45,
                        'kind': day.get('kind') or 'strength', 'exercises': _clean_exercises(day.get('exercises'))}
    return out


def _meals_today(p: FitnessPlan | None) -> dict | None:
    if not p:
        return None
    try:
        body = json.loads(p.body_json or '{}')
    except ValueError:
        return None
    days = body.get('days') or {}
    meals = (days.get(DOW[date.today().weekday()]) if isinstance(days, dict) else None) or body.get('meals') or []
    return {'id': p.id, 'title': p.title, 'today': [
        {'slot': sanitize_text(str(m.get('slot') or ''))[:20], 'name': sanitize_text(str(m.get('name') or ''))[:140],
         'hands': sanitize_text(str(m.get('hands') or ''))[:40], 'kcal': _num(m.get('kcal'), 0, 3000), 'protein': _num(m.get('protein'), 0, 300)}
        for m in meals[:6] if isinstance(m, dict)]}


def _streak(member: str) -> int:
    since = date.today() - timedelta(days=60)
    days = {w.started_at.date() for w in FitnessWorkout.query.filter(FitnessWorkout.member_name == member,
                                                                     FitnessWorkout.started_at >= datetime.combine(since, datetime.min.time())).all()}
    days |= {d.day for d in FitnessDay.query.filter(FitnessDay.member_name == member, FitnessDay.day >= since).all()
             if (d.active_min or 0) >= 20}
    day = date.today() if date.today() in days else date.today() - timedelta(days=1)
    n = 0
    while day in days:
        n += 1
        day -= timedelta(days=1)
    return n


def _greeting(member: str, prof: dict, today: dict, last: FitnessWorkout | None, plan: dict | None, minor: bool) -> str:
    first = member.split(' ')[0]
    bits = []
    if last and last.started_at and last.started_at.date() == date.today():
        bits.append(f"{last.duration_min} minutes of {last.title.lower()} today. Love it! 🔥")
    elif today.get('steps'):
        bits.append(f"{today['steps']:,} steps so far today.")
    if today.get('sleep_min'):
        h, m = divmod(today['sleep_min'], 60)
        bits.append(f"You slept {h}h {m}m{', so we can push today' if today['sleep_min'] >= 420 else ', so let’s keep it lighter'}.")
    if plan and plan.get('today'):
        bits.append(f"Today’s plan: {plan['today']['title']}.")
    elif plan and plan.get('rest_day'):
        bits.append('Today is a recovery day: a walk or some stretching keeps you fresh.')
    if not prof['complete']:
        return f"Hi {first}! I’m Coach Mavae. Fill in your health profile and I’ll build your plan, your calories and your meals around you. 💪"
    if minor:
        return f"Hey {first}! " + (' '.join(bits) or 'Ready to move? Pick a game or sport and let’s go!')
    return f"Hey {first}! " + (' '.join(bits) or 'Ready when you are. Want a plan for this week?')


@main_bp.route('/api/fitness/summary')
def api_fitness_summary():
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    viewer = _viewer()
    row = _profile(member)
    minor = _minor(member, row)
    prof = _profile_json(member, row)
    today = date.today()
    now = datetime.now()

    day_rows = {d.day: d for d in FitnessDay.query.filter(FitnessDay.member_name == member, FitnessDay.day >= today - timedelta(days=6)).all()}
    wk_rows = FitnessWorkout.query.filter(FitnessWorkout.member_name == member,
                                          FitnessWorkout.started_at >= datetime.combine(today - timedelta(days=30), datetime.min.time())
                                          ).order_by(FitnessWorkout.started_at.desc()).all()
    by_day: dict = {}
    for w in wk_rows:
        by_day.setdefault(w.started_at.date(), []).append(w)

    def active_for(d: date) -> float:
        r = day_rows.get(d)
        if r and r.active_kcal is not None:
            return r.active_kcal
        return sum(w.calories or 0 for w in by_day.get(d, []))

    bmr = prof['bmr'] or 0
    t = day_rows.get(today)
    resting_today = (t.resting_kcal if t and t.resting_kcal else fm.resting_so_far(bmr, now))
    active_today = active_for(today)
    today_json = {
        'resting_kcal': round(resting_today), 'active_kcal': round(active_today), 'total_kcal': round(resting_today + active_today),
        'steps': t.steps if t else None, 'step_goal': (row.step_goal if row else None) or 8000,
        'active_min': (t.active_min if t and t.active_min is not None else sum(w.duration_min or 0 for w in by_day.get(today, []))),
        'resting_hr': t.resting_hr if t else None, 'sleep_min': t.sleep_min if t else None,
        'eaten_kcal': None if minor else (t.eaten_kcal if t else None), 'protein_g': None if minor else (t.protein_g if t else None),
        'synced_at': (row.last_watch_sync.isoformat() + 'Z') if row and row.last_watch_sync else None,
    }
    week = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        r = day_rows.get(d)
        rest = r.resting_kcal if r and r.resting_kcal else (fm.resting_so_far(bmr, now) if d == today else bmr)
        week.append({'day': d.isoformat(), 'resting': round(rest), 'active': round(active_for(d)),
                     'eaten': None if minor else (r.eaten_kcal if r and r.eaten_kcal else None),
                     'minutes': sum(w.duration_min or 0 for w in by_day.get(d, []))})

    weights = []
    if not minor:
        seen = {}
        for wrow in FitnessWeight.query.filter(FitnessWeight.member_name == member, FitnessWeight.day >= today - timedelta(days=120)).order_by(FitnessWeight.day).all():
            if wrow.day not in seen or wrow.source == 'manual':
                seen[wrow.day] = wrow.kg
        weights = [{'day': d.isoformat(), 'kg': round(kg, 2)} for d, kg in sorted(seen.items())]
    rate = None
    if len(weights) >= 4:
        span = (date.fromisoformat(weights[-1]['day']) - date.fromisoformat(weights[0]['day'])).days
        if span >= 14:
            first = sum(w['kg'] for w in weights[:3]) / 3
            last = sum(w['kg'] for w in weights[-3:]) / 3
            rate = (last - first) / (span / 7)

    monday = today - timedelta(days=today.weekday())
    this_week = [w for w in wk_rows if w.started_at.date() >= monday]
    plan = _plan_today(_plan(member, 'training'))
    goals = [_goal_json(g) for g in FitnessGoal.query.filter_by(member_name=member, done=False).order_by(FitnessGoal.id).all()]
    if row and not minor and row.goal == 'lose_fat' and row.goal_weight_kg and weights and not any(g['kind'] == 'weight' for g in goals):
        start, now_kg = weights[0]['kg'], weights[-1]['kg']
        if start > row.goal_weight_kg:
            lb = lambda kg: round(kg * 2.20462)
            goals.insert(0, {'id': None, 'kind': 'weight', 'title': f'Lose {lb(start) - lb(row.goal_weight_kg)} lb ({lb(start)} → {lb(row.goal_weight_kg)})',
                             'status': f'{(start - now_kg) * 2.20462:.1f} lb down', 'progress': max(0, min(1, (start - now_kg) / (start - row.goal_weight_kg)))})
    photos = [{'id': p.id, 'url': f'/fitness/photo/{p.id}', 'caption': p.caption or ''}
              for p in FitnessPhoto.query.filter_by(member_name=member).order_by(FitnessPhoto.id.desc()).limit(8).all()]
    quotes = KID_QUOTES if minor else QUOTES
    n = today.toordinal()
    last = wk_rows[0] if wk_rows else None
    goal_days = (row.days_per_week if row else None) or 3
    settings = _settings_json(row)
    return jsonify({
        'ok': True, 'member': member, 'viewer': viewer, 'members': _members_for(viewer), 'is_child': minor,
        'profile': prof, 'today': today_json, 'week': week, 'weights': weights, 'weekly_rate_kg': rate,
        'workouts': [_workout_json(w) for w in wk_rows[:8]], 'workouts_week': len({w.started_at.date() for w in this_week}),
        'workouts_goal': goal_days, 'minutes_week': sum(w.duration_min or 0 for w in this_week), 'streak': _streak(member),
        'plan': plan, 'meals': None if minor else _meals_today(_plan(member, 'meals')), 'goals': goals,
        'quote': {'text': quotes[n % len(quotes)]}, 'wall_quotes': [quotes[(n + 3) % len(quotes)], quotes[(n + 7) % len(quotes)]],
        'photos': photos, 'routines': [_routine_json(r) for r in FitnessRoutine.query.filter_by(member_name=member).order_by(FitnessRoutine.updated_at.desc()).limit(12).all()],
        'coach': {'greeting': _greeting(member, prof, today_json, last, plan, minor), 'suggestions': _suggestions(prof, minor, plan)},
        'watch': settings['watch'], 'wger': settings['wger'], 'step_goal': settings['step_goal'],
    })


def _suggestions(prof: dict, minor: bool, plan: dict | None) -> list[str]:
    if minor:
        return ['Give me a fun 15-minute workout', 'Help me get faster for my sport', 'What should I eat before a game?', 'Stretches for after practice']
    out = []
    if not plan:
        out.append('Build me a 12-week plan')
    out += ['Plan my meals this week', 'I’m sore, what should I do today?']
    if prof.get('goal') == 'sport':
        out.append('Get me ready for my season')
    out += ['Make today 30 minutes', 'How am I doing?']
    return out[:5]


# ---------------------------------------------------------------- Coach Mavae
def _coach_context(member: str) -> dict:
    row = _profile(member)
    minor = _minor(member, row)
    prof = _profile_json(member, row)
    recent = FitnessWorkout.query.filter_by(member_name=member).order_by(FitnessWorkout.started_at.desc()).limit(10).all()
    days = FitnessDay.query.filter(FitnessDay.member_name == member, FitnessDay.day >= date.today() - timedelta(days=13)).order_by(FitnessDay.day).all()
    weights = FitnessWeight.query.filter_by(member_name=member).order_by(FitnessWeight.day.desc()).limit(10).all()
    plan = _plan(member, 'training')
    meals = _plan(member, 'meals')
    return {
        'name': member, 'minor': minor, 'age': fm.age_on(row.birth_date) if row else None,
        'profile': {k: (v.isoformat() if isinstance(v, date) else v) for k, v in prof.items()},
        'today': date.today().isoformat(), 'weekday': DOW[date.today().weekday()],
        'recent_workouts': [{'date': w.started_at.date().isoformat(), 'title': w.title, 'kind': w.kind, 'minutes': w.duration_min,
                             'kcal': round(w.calories or 0), 'avg_hr': w.avg_hr, 'rpe': w.rpe} for w in recent],
        'days': [{'date': d.day.isoformat(), 'steps': d.steps, 'active_kcal': d.active_kcal, 'resting_hr': d.resting_hr,
                  'sleep_min': d.sleep_min} for d in days],
        'weights_kg': [{'date': w.day.isoformat(), 'kg': w.kg} for w in weights],
        'training_plan': json.loads(plan.body_json or '{}') | {'title': plan.title, 'phase': plan.phase, 'weeks': plan.weeks,
                                                                'starts_on': plan.starts_on.isoformat() if plan.starts_on else None} if plan else None,
        'meal_plan_title': meals.title if meals else None,
        'routines': [r.name for r in FitnessRoutine.query.filter_by(member_name=member).all()][:20],
        'goals': [g.title for g in FitnessGoal.query.filter_by(member_name=member, done=False).all()][:10],
    }


def _save_coach_output(member: str, reply: dict) -> list[str]:
    saved = []
    minor = _minor(member, _profile(member))
    plan = reply.get('plan')
    if isinstance(plan, dict) and plan.get('kind') in {'training', 'meals'} and not (minor and plan['kind'] == 'meals'):
        body = plan.get('body') if isinstance(plan.get('body'), dict) else {}
        FitnessPlan.query.filter_by(member_name=member, kind=plan['kind'], active=True).update({'active': False})
        db.session.add(FitnessPlan(member_name=member, kind=plan['kind'], title=sanitize_text(str(plan.get('title') or 'My plan'))[:160],
                                   phase=sanitize_text(str(plan.get('phase') or ''))[:120], starts_on=_date(plan.get('starts_on')) or date.today(),
                                   weeks=int(_num(plan.get('weeks'), 1, 52) or 4), body_json=json.dumps(body)[:200000], active=True))
        saved.append('Your new training plan is on your dashboard 💪' if plan['kind'] == 'training' else 'Your meal plan is on your dashboard 🥗')
    routine = reply.get('routine')
    if isinstance(routine, dict) and routine.get('name'):
        exercises = _clean_exercises(routine.get('exercises'))
        if exercises:
            db.session.add(FitnessRoutine(member_name=member, name=sanitize_text(str(routine['name']))[:120], made_by='coach',
                                          kind=routine.get('kind') if routine.get('kind') in KINDS else 'strength',
                                          days=sanitize_text(str(routine.get('days') or ''))[:60], exercises_json=json.dumps(exercises)))
            saved.append(f"Saved “{routine['name']}” to your workouts")
    goal = reply.get('goal')
    if isinstance(goal, dict) and goal.get('title'):
        g = _save_goal(member, goal)
        if not isinstance(g, str):
            saved.append('Goal added 🎯')
    if saved:
        db.session.commit()
    return saved


@main_bp.route('/api/fitness/coach', methods=['POST'])
def api_fitness_coach():
    from . import mavae_conversations as convo
    from .mavae import _bridge, _who
    data = request.get_json(silent=True) or {}
    member, denied = _whose(data.get('member'))
    if denied:
        return denied
    message = sanitize_text(str(data.get('message') or '')).strip()[:800]
    if not message:
        return jsonify({'ok': False, 'error': 'Ask me something!'}), 400
    key_name = f'fx_coach_{member}'
    conversation = convo.open_conversation(member, session.get(key_name), 'hub')
    history = convo.history_for(conversation) if conversation is not None else []
    url, key = _bridge()
    if not url or not key:
        return jsonify({'ok': True, 'text': "My coaching brain (MILLITOP) isn't connected right now. Your dashboard still works, so try me again soon!", 'choices': []})
    try:
        r = requests.post(f'{url}/api/hub/mavae/coach', json={**_who(member), 'context': _coach_context(member),
                                                               'message': message, 'history': history[-12:]},
                          headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Fitness/1'}, timeout=150)
        reply = r.json() if r.content else {}
    except (requests.RequestException, ValueError):
        reply = {}
    if not isinstance(reply, dict) or not reply.get('text'):
        return jsonify({'ok': True, 'text': "I couldn't think that through just now. Give me a second and ask again?", 'choices': []})
    text = str(reply['text'])[:4000]
    saved = _save_coach_output(member, reply)
    payload = {'ok': True, 'text': text, 'choices': [str(c)[:60] for c in (reply.get('choices') or [])][:5],
               'saved': ' · '.join(saved), 'mood': reply.get('mood')}
    if conversation is not None:
        convo.save_exchange(conversation, member, message, {'text': text, 'mood': reply.get('mood')})
        session[key_name] = conversation.id
    return jsonify(payload)
