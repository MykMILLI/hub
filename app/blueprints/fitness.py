"""Fitness: health profile, dashboard data, workouts, custom workouts, goals,
motivation wall, the built-in exercise library, the Galaxy Watch sync, and Coach Mavae.

Privacy: health data is personal. You see your own; grown-ups can also open their
kids' pages; nobody opens another adult's. Kids get no calorie targets or weight goals.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import secrets
import threading
import time
import uuid
from urllib.parse import urlencode
from datetime import date, datetime, timedelta

import requests
from flask import current_app, jsonify, redirect, render_template, request, send_from_directory, session

from . import main_bp
from .. import db
from ..models import (FamilyMember, FitnessDay, FitnessExercise, FitnessMeasure, FitnessSyncLog, FitnessGoal, FitnessPhoto, FitnessPlan, FitnessProfile,
                      FitnessRoutine, FitnessWeight, FitnessWorkout)
from ..security import sanitize_text
from ..services import fitness_math as fm
from ..services import fitness_measures as fmeas
from ..services import exercise_library

KINDS = {'strength', 'hiit', 'cardio', 'mobility', 'sport', 'running', 'walking', 'cycling', 'swimming', 'yoga',
         'hiking', 'soccer', 'basketball', 'other'}
ACTIVITY_LEVELS = set(fm.ACTIVITY)
GOALS = set(fm.GOAL_LABELS)
DIETS = {'balanced', 'vegetarian', 'vegan', 'pescatarian', 'low_carb', 'halal'}
PHOTO_TYPES = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}

# Short motivation lines (our own and well-worn gym sayings) for the hero and the ticker.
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
    'Small steps every day add up to big miles.',
    'You are one workout away from a better mood.',
    'Doubt kills more dreams than failure ever will. Lace up.',
    'Earn the shower.',
    'The weights don’t care about your excuses.',
    'Be stronger than your strongest excuse.',
    'Hydrate. Show up. Repeat.',
    'Your only competition is who you were yesterday.',
    'Champions are made when nobody is watching.',
    'One more rep. One more lap. One more day.',
    'Tired is a feeling. Done is a decision.',
    'Good things come to those who sweat.',
    'Strong mind, strong body, strong family.',
    'The pain of discipline weighs ounces. The pain of regret weighs tons.',
    'You didn’t come this far to only come this far.',
    'Consistency beats intensity when intensity quits.',
    'A walk counts. A stretch counts. You count.',
    'Muscles are built in the gym, made in the kitchen, and finished in bed. Sleep matters.',
    'Some days you crush it. Some days you just show up. Both count.',
    'The best project you’ll ever work on is you.',
    'Run the mile you’re in.',
    'Breathe in confidence, breathe out doubt.',
    'Your future self is cheering for you right now.',
    'Don’t wish for it. Work for it.',
    'Every champion was once a beginner who refused to give up.',
    'Strength grows in the moments you think you can’t go on but keep going anyway.',
    'Protein, water, sleep, steps. The boring stuff is the magic.',
    'You’ll never regret the workout you did.',
    'Personal records are just yesterday’s limits, broken.',
    'Make your heart work today so it works for you for years.',
    'Win the morning, win the day.',
    'Less scrolling, more strolling.',
    'Results happen over time, not overnight.',
    'Sore today, strong tomorrow.',
]
KID_QUOTES = [
    'Every time you play hard, your heart gets stronger!',
    'Champions practice even when nobody is watching.',
    'Run, jump, climb: your body loves to move!',
    'Try your best, have fun, and high-five your team.',
    'Being brave means trying the hard thing again.',
    'Mistakes mean you’re learning. Keep going!',
    'Water, sleep and play make you super strong.',
    'Great teammates cheer for each other.',
    'Every practice makes you a little bit better.',
    'Eat your colors: red, orange, yellow, green and purple!',
    'You can do hard things.',
    'Fast feet, big heart, never quit.',
    'Stretch like a cat, jump like a frog, run like a cheetah!',
    'Winning is fun. Trying your best is even better.',
    'Your body is amazing. Treat it like a superhero.',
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


def _plain(value) -> str:
    """Tags stripped, but '&' kept as '&' ("Barbell & rack"), since pages escape on display."""
    return sanitize_text(str(value or '')).replace('&amp;', '&')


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
    if 'equipment' in data:                         # a save that leaves the lists out keeps them
        row.equipment = _plain(data.get('equipment'))[:300]
    if data.get('workout_place') in {'home', 'gym', 'both', 'outside'}:
        row.workout_place = data['workout_place']
    if 'gym_equipment' in data:
        row.gym_equipment = _plain(data.get('gym_equipment'))[:600]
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
            'workout_place': row.workout_place or '', 'gym_equipment': row.gym_equipment or '',
            'parq': _parq(row), 'injuries': row.injuries or '', 'conditions': row.conditions or '', 'diet': row.diet,
            'allergies': row.allergies or '', 'meals_per_day': row.meals_per_day,
        })
    return out


# ---------------------------------------------------------------- pages
@main_bp.route('/fitness')
def fitness_page():
    # Someone following a trainer's plan lands on it (it looks like their trainer's app);
    # "More fitness" there comes back here with ?all=1.
    viewer = _viewer()
    if viewer and not request.args.get('all') and not request.args.get('member'):
        from .fitness_program import program_row
        try:
            if program_row(viewer):
                return redirect('/fitness/plan')
        except Exception:
            current_app.logger.warning('Fitness plan check failed', exc_info=True)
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
    return jsonify({'ok': True})


# ---------------------------------------------------------------- workouts
def _workout_json(w: FitnessWorkout) -> dict:
    return {'id': w.id, 'source': w.source, 'kind': w.kind, 'title': w.title, 'started_at': w.started_at.isoformat() if w.started_at else None,
            'duration_min': w.duration_min, 'calories': round(w.calories) if w.calories else None, 'avg_hr': w.avg_hr,
            'distance_m': w.distance_m, 'rpe': w.rpe, 'notes': w.notes or '', 'sets': json.loads(w.sets_json or '[]'),
            'zone_min': w.zone_min, 'debrief': json.loads(w.debrief_json or 'null')}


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
        one = {'exercise': sanitize_text(str(s.get('exercise') or ''))[:100], 'ex_id': _ex_id(s),
               'reps': int(_num(s.get('reps'), 0, 500) or 0) or None, 'weight_kg': _num(s.get('weight_kg'), 0, 500)}
        if _num(s.get('rpe'), 1, 10):
            one['rpe'] = int(_num(s.get('rpe'), 1, 10))
        if _num(s.get('seconds'), 1, 36000):                       # a timed block: warm-up, cardio, a plank
            one['seconds'] = int(_num(s.get('seconds'), 1, 36000))
        if _num(s.get('distance_mi'), 0, 200):
            one['distance_mi'] = round(_num(s.get('distance_mi'), 0, 200), 2)
        sets.append(one)
    prof = _profile(member)
    kcal = _num(data.get('calories'), 0, 5000) or fm.workout_kcal(kind, minutes, prof.weight_kg if prof else None)
    w = FitnessWorkout(member_name=member, source='manual', kind=kind, title=title, started_at=started, duration_min=minutes,
                       calories=kcal, sets_json=json.dumps(sets), rpe=int(_num(data.get('rpe'), 1, 10) or 0) or None,
                       notes=sanitize_text(str(data.get('notes') or ''))[:500])
    w.zone_min = _num(data.get('zone_min'), 0, 600)
    w.avg_hr = int(_num(data.get('avg_hr'), 30, 240) or 0) or None
    w.max_hr = int(_num(data.get('max_hr'), 30, 240) or 0) or None
    if _num(data.get('distance_mi'), 0, 200):
        w.distance_m = round(_num(data.get('distance_mi'), 0, 200) * 1609.344)
    db.session.add(w)
    db.session.commit()
    from .fitness_social import post_workout
    _share_quietly(lambda: post_workout(member, w))
    db.session.commit()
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


def _ex_id(x: dict) -> int | None:
    v = x.get('ex_id')
    return int(v) if str(v or '').isdigit() else None


def _clean_exercises(items) -> list[dict]:
    out = []
    for x in (items or [])[:40]:
        if not isinstance(x, dict) or not str(x.get('name') or '').strip():
            continue
        out.append({'name': sanitize_text(str(x['name'])).strip()[:100],
                    'ex_id': _ex_id(x),
                    'muscles': sanitize_text(str(x.get('muscles') or ''))[:80],
                    'sets': int(_num(x.get('sets'), 1, 20) or 3), 'reps': sanitize_text(str(x.get('reps') or '10'))[:20],
                    'load': sanitize_text(str(x.get('load') or ''))[:20], 'rest_s': int(_num(x.get('rest_s'), 0, 600) or 60),
                    'tempo': sanitize_text(str(x.get('tempo') or ''))[:12], 'note': sanitize_text(str(x.get('note') or ''))[:120],
                    'cues': [sanitize_text(str(c))[:120] for c in (x.get('cues') or [])[:4] if str(c).strip()] if isinstance(x.get('cues'), list) else []})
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
    if not exercise_library.STATUS['running'] and FitnessExercise.query.first() is None:
        exercise_library.start_loading(current_app._get_current_object())   # first search fills the library, once
    return jsonify({'ok': True, 'exercises': exercise_library.search(request.args.get('q', ''))})


@main_bp.route('/api/fitness/exercises/<int:eid>')
def api_fitness_exercise(eid: int):
    member, denied = _whose(None)
    if denied:
        return denied
    e = db.session.get(FitnessExercise, eid)
    if not e:
        return jsonify({'ok': False, 'error': 'Not found'}), 404
    return jsonify({'ok': True, 'exercise': exercise_library.as_json(e) | {
        'description': e.description or '', 'muscles_secondary': e.muscles_secondary or '', 'aliases': e.aliases or '',
        'credit': f"{e.license or 'CC-BY-SA 4.0'}{(' · ' + e.author) if e.author else ''} · wger.de"}})


@main_bp.route('/fitness/exercise-image/<int:eid>')
def fitness_exercise_image(eid: int):
    e = db.session.get(FitnessExercise, eid)
    if not e or not e.image_file or not _viewer():
        return ('', 404)
    return send_from_directory(exercise_library.image_dir(current_app), e.image_file, max_age=7 * 86400)


@main_bp.route('/fitness/howto-image/<ex_id>/<int:n>')
def fitness_howto_image(ex_id: str, n: int):
    """Start (0) and finish (1) photos for the in-app how-tos (free-exercise-db, cached on first use)."""
    from ..services import exercise_howto
    if not _viewer():
        return ('', 404)
    path = exercise_howto.image_path(os.path.join(exercise_library.image_dir(current_app), 'howto'), ex_id, n)
    if not path:
        return ('', 404)
    return send_from_directory(os.path.dirname(path), os.path.basename(path), max_age=30 * 86400)


@main_bp.route('/api/fitness/library', methods=['GET', 'POST'])
def api_fitness_library():
    member, denied = _whose(None)
    if denied:
        return denied
    if request.method == 'POST':
        if not _is_admin(_viewer()):
            return jsonify({'ok': False, 'error': 'Only an admin can reload the exercise library.'}), 403
        exercise_library.start_loading(current_app._get_current_object())
    return jsonify(_library_json())


def _library_json() -> dict:
    st = exercise_library.STATUS
    return {'ok': True, 'count': FitnessExercise.query.count(), 'running': st['running'], 'done': st['done'], 'total': st['total'],
            'images': st['images'], 'error': st['error'], 'credit': exercise_library.CREDIT}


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
    was_done = bool(g.done)
    g.done = bool(data.get('done'))
    if g.done and not was_done:
        from .fitness_social import add_post
        _share_quietly(lambda: add_post(member, 'goal', f'Goal reached: {title}', '', {'stats': []}, auto=True))
    return g


def _share_quietly(job) -> None:
    """A family-feed post never gets in the way of saving the thing itself."""
    try:
        job()
    except Exception:
        current_app.logger.warning('fitness feed post failed', exc_info=True)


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


# ---------------------------------------------------------------- watch settings
@main_bp.route('/api/fitness/settings', methods=['GET', 'POST'])
def api_fitness_settings():
    data = request.get_json(silent=True) or {}
    member, denied = _whose(None)
    if denied:
        return denied
    row = _profile(member, create=request.method == 'POST')
    if request.method == 'POST':
        action = data.get('action')
        if action == 'watch_token':
            token = 'mvh_' + secrets.token_urlsafe(30)
            row.sync_token_hash = hashlib.sha256(token.encode()).hexdigest()
            row.sync_token_hint = token[-4:]
            _sync_log('pair', 0, 'New sync code made (scan it or tap Connect in the app)', member=member, token=token, ok=True)
            db.session.commit()
            server = _public_base(data.get('origin'))
            link = f"{server}/connect/mavae-phone?{urlencode({'server': server, 'code': token})}"
            return jsonify({'ok': True, 'token': token, 'sync_url': server + '/api/health-sync', 'server': server, 'link': link,
                            'qr': _qr_data_uri(link),
                            'message': 'Scan the code with your phone. It works once and isn’t shown again.'} | _settings_json(row))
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
    return {'is_admin': _is_admin(_viewer()),
            'watch': {'linked': bool(row and row.sync_token_hash), 'hint': (row.sync_token_hint if row else '') or '',
                      'last_sync': row.last_watch_sync.isoformat() if row and row.last_watch_sync else None},
            'step_goal': (row.step_goal if row else None) or 8000}


def _is_admin(name: str) -> bool:
    from ..permissions import is_admin_name
    return bool(name and is_admin_name(name))


# ---------------------------------------------------------------- Galaxy Watch (Health Connect) sync
# ---------------------------------------------------------------- sync history (to trace "it won't connect")
def _public_base(origin=None) -> str:
    """The address the phone should use: the browser's own (when it matches this host), else a careful guess.
    Behind the house proxy Flask sees http even when people use https."""
    from urllib.parse import urlparse
    o = urlparse(str(origin or ''))
    if o.scheme in ('http', 'https') and o.netloc and o.netloc.lower() == (request.host or '').lower():
        return f'{o.scheme}://{o.netloc}'
    proto = (request.headers.get('X-Forwarded-Proto') or '').split(',')[0].strip().lower()
    host = request.host or ''
    if proto not in ('http', 'https'):
        bare = host.split(':')[0]
        looks_local = ':' in host or bare == 'localhost' or bare.replace('.', '').isdigit()
        proto = request.scheme if looks_local else 'https'
    return f'{proto}://{host}'


def _client_ip() -> str:
    return (request.headers.get('X-Forwarded-For') or request.remote_addr or '').split(',')[0].strip()[:64]


def _qr_data_uri(text: str) -> str:
    try:
        import base64
        import qrcode
        img = qrcode.make(text, box_size=8, border=2)
        buf = io.BytesIO()
        img.save(buf, format='PNG')
        return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
    except Exception:   # no qrcode library: the page still shows the Connect button and the code
        return ''


def _sync_log(kind: str, status: int, reason: str, member: str | None = None, token: str = '', ok: bool = False, **counts) -> None:
    """Adds one line to the sync history (and the server log). Never breaks the request."""
    try:
        app_v = sanitize_text(request.headers.get('X-Mavae-App') or '')[:40]
        device = sanitize_text(request.headers.get('X-Mavae-Device') or '')[:120]
        hint = token[-4:] if len(token) >= 8 else ''
        db.session.add(FitnessSyncLog(member_name=member or '', ok=ok, kind=kind, status=status, reason=reason[:300], code_hint=hint,
                                      app_version=app_v, device=device, ip=_client_ip(), **counts))
        current_app.logger.info('health-sync %s %s member=%s status=%s code=…%s app=%s device=%s ip=%s: %s',
                                kind, 'ok' if ok else 'FAILED', member or '?', status, hint, app_v, device, _client_ip(), reason)
        if secrets.randbelow(50) == 0:   # keep the newest 2000 lines
            cutoff = FitnessSyncLog.query.order_by(FitnessSyncLog.id.desc()).offset(2000).first()
            if cutoff:
                FitnessSyncLog.query.filter(FitnessSyncLog.id <= cutoff.id).delete()
    except Exception:
        current_app.logger.warning('could not write the sync history', exc_info=True)


def _bearer() -> str:
    auth = request.headers.get('Authorization', '')
    return auth[7:].strip() if auth.lower().startswith('bearer ') else ''


def _token_profile(token: str) -> FitnessProfile | None:
    if not token.startswith('mvh_'):
        return None
    return FitnessProfile.query.filter_by(sync_token_hash=hashlib.sha256(token.encode()).hexdigest()).first()


@main_bp.route('/api/health-sync', methods=['POST'])
def api_health_sync():
    """Called by the Mavae Android app. Safe to repeat: everything is matched by id or day."""
    token = _bearer()
    if not token:
        _sync_log('sync', 401, 'No sync code was sent', token=token)
        db.session.commit()
        return jsonify({'ok': False, 'error': 'The app sent no sync code. Connect the app again.', 'reason': 'no_code'}), 401
    row = _token_profile(token)
    if not row:
        _sync_log('sync', 401, 'Sync code not recognised (replaced by a newer code, turned off, or mistyped)', token=token)
        db.session.commit()
        return jsonify({'ok': False, 'error': 'Home Hub doesn’t recognise this sync code. It may have been replaced by a newer one. Connect the app again.',
                        'reason': 'unknown_code'}), 401
    try:
        member, added, updated, n_days, n_weights = _apply_sync(row, request.get_json(silent=True) or {})
    except Exception as err:
        db.session.rollback()
        current_app.logger.exception('health-sync failed while saving')
        _sync_log('sync', 500, f'Home Hub failed while saving: {type(err).__name__}', member=row.member_name, token=token)
        db.session.commit()
        return jsonify({'ok': False, 'error': 'Home Hub had a problem saving your data. It has been logged.', 'reason': 'server'}), 500
    _sync_log('sync', 200, f'Synced {added} new and {updated} updated workouts, {n_days} days, {n_weights} weigh-ins',
              member=member, token=token, ok=True, workouts=added + updated, days=n_days, weights=n_weights)
    db.session.commit()
    return jsonify({'ok': True, 'member': member, 'workouts_added': added, 'workouts_updated': updated})


@main_bp.route('/api/health-sync/report', methods=['POST'])
def api_health_sync_report():
    """The app tells Home Hub about a problem on the phone (Health Connect refused, no data, …)."""
    data = request.get_json(silent=True) or {}
    token = _bearer()
    row = _token_profile(token) if token else None
    stage = sanitize_text(str(data.get('stage') or 'app'))[:40]
    message = sanitize_text(str(data.get('message') or ''))[:250]
    _sync_log('report', 0, f'{stage}: {message}', member=row.member_name if row else None, token=token)
    db.session.commit()
    return jsonify({'ok': True})


def _apply_sync(row: FitnessProfile, data: dict) -> tuple[str, int, int, int, int]:
    n_days = n_weights = 0
    member = row.member_name
    added = updated = 0
    new_workouts: list = []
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
            new_workouts.append(rec)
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
        n_days += 1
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
            n_weights += 1
            _upsert_weight(member, day, kg, 'watch', _num(wt.get('body_fat'), 3, 60))
            if day >= date.today() - timedelta(days=1):
                row.weight_kg = kg
    for m in (data.get('measures') or [])[:3000]:
        day = _date(m.get('date')) if isinstance(m, dict) else None
        value = fmeas.clean(m.get('kind'), m.get('value')) if isinstance(m, dict) else None
        if not day or value is None:
            continue
        kind = str(m['kind'])
        rec = FitnessMeasure.query.filter_by(member_name=member, day=day, kind=kind, source='watch').first()
        if rec is None:
            db.session.add(FitnessMeasure(member_name=member, day=day, kind=kind, value=value, source='watch'))
        else:
            rec.value = value
        if kind == 'height_cm' and not row.height_cm:
            row.height_cm = value
    row.last_watch_sync = datetime.utcnow()
    if new_workouts:
        db.session.flush()
        from .fitness_social import post_workout
        recent = datetime.now() - timedelta(days=2)           # the first sync brings 30 days: only post the fresh ones
        for rec in new_workouts:
            if rec.started_at and rec.started_at >= recent:
                _share_quietly(lambda rec=rec: post_workout(member, rec))
    return member, added, updated, n_days, n_weights


@main_bp.route('/api/fitness/sync-log')
def api_fitness_sync_log():
    """Recent sync attempts: your own, and (for admins) ones whose code wasn't recognised."""
    member, denied = _whose(request.args.get('member'))
    if denied:
        return denied
    q = FitnessSyncLog.query
    if _is_admin(_viewer()):
        q = q.filter(FitnessSyncLog.member_name.in_([member, '']))
    else:
        q = q.filter(FitnessSyncLog.member_name == member)
    rows = q.order_by(FitnessSyncLog.id.desc()).limit(40).all()
    return jsonify({'ok': True, 'log': [{'at': r.at.isoformat() + 'Z', 'ok': r.ok, 'kind': r.kind, 'status': r.status, 'reason': r.reason,
                                         'code': r.code_hint or '', 'app': r.app_version or '', 'device': r.device or '',
                                         'mine': bool(r.member_name)} for r in rows]})


# ---------------------------------------------------------------- pairing the phone
@main_bp.route('/connect/mavae-phone')
def fitness_watch_link():
    """What a scanned pairing QR code opens on the phone: it hands the code to the Mavae app."""
    server = _public_base(request.args.get('server'))
    code = str(request.args.get('code') or '')
    if not code.startswith('mvh_') or len(code) > 80:
        code = ''
    app_link = f"mavae://connect?{urlencode({'server': server, 'code': code})}"
    intent = f"intent://connect?{urlencode({'server': server, 'code': code})}#Intent;scheme=mavae;package=net.millitop.mavae_health;end"
    resp = current_app.make_response(render_template('fitness_link.html', mode='scan', app_link=app_link, intent=intent, ok=bool(code)))
    resp.headers['Cache-Control'] = 'no-store'
    resp.headers['Referrer-Policy'] = 'no-referrer'
    return resp


@main_bp.route('/fitness/connect-phone')
def fitness_connect_phone():
    """Opened inside the Mavae app's own Home Hub page: makes a code and hands it straight to the app."""
    if not _viewer():
        return ('', 401)
    resp = current_app.make_response(render_template('fitness_link.html', mode='inapp', app_link='', intent='', ok=True))
    resp.headers['Cache-Control'] = 'no-store'
    return resp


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


def equipment_text(row: FitnessProfile | None) -> str:
    """Where they train and what's there, in words Coach Mavae plans around ('' when they haven't said)."""
    if not row or not (row.equipment or row.gym_equipment):
        return ''
    place = {'home': 'at home', 'gym': 'at a gym', 'both': 'at home and at a gym', 'outside': 'outdoors / at a park'}.get(row.workout_place or '', '')
    parts = [f'Trains {place}.' if place else '']
    if row.equipment:
        parts.append(f'Home equipment: {row.equipment}.')
    if row.gym_equipment and row.workout_place in ('gym', 'both', None, ''):
        parts.append(f'Gym equipment: {row.gym_equipment}.')
    return ' '.join(p for p in parts if p)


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
    if prof['complete'] and not (prof.get('equipment') or prof.get('gym_equipment')):
        bits.append('Before I plan your workouts: what equipment do you have at home or at your gym? Tap 🩺 Profile, or just tell me below.')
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

    from .fitness_food import day_totals, macro_targets
    from .fitness_detail import ticker
    food = day_totals(member, today - timedelta(days=6), today)   # what they logged in Home Hub wins over other apps
    bmr = prof['bmr'] or 0
    t = day_rows.get(today)
    resting_today = (t.resting_kcal if t and t.resting_kcal else fm.resting_so_far(bmr, now))
    active_today = active_for(today)
    today_json = {
        'resting_kcal': round(resting_today), 'active_kcal': round(active_today), 'total_kcal': round(resting_today + active_today),
        'steps': t.steps if t else None, 'step_goal': (row.step_goal if row else None) or 8000,
        'active_min': (t.active_min if t and t.active_min is not None else sum(w.duration_min or 0 for w in by_day.get(today, []))),
        'resting_hr': t.resting_hr if t else None, 'sleep_min': t.sleep_min if t else None,
        'eaten_kcal': None if minor else (round(food[today]['kcal']) if today in food else (t.eaten_kcal if t else None)),
        'protein_g': None if minor else (round(food[today]['protein_g']) if today in food else (t.protein_g if t else None)),
        'synced_at': (row.last_watch_sync.isoformat() + 'Z') if row and row.last_watch_sync else None,
    }
    week = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        r = day_rows.get(d)
        rest = r.resting_kcal if r and r.resting_kcal else (fm.resting_so_far(bmr, now) if d == today else bmr)
        week.append({'day': d.isoformat(), 'resting': round(rest), 'active': round(active_for(d)),
                     'eaten': None if minor else (round(food[d]['kcal']) if d in food else (r.eaten_kcal if r and r.eaten_kcal else None)),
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
    if plan and plan.get('today'):
        try:                                           # the Today card's preview, shaped like the session
            from .fitness_trainer import today_outline
            plan['today'].update(today_outline(member, plan['today']))
        except Exception:                              # the dashboard must still load
            current_app.logger.exception('Fitness: today outline failed')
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
        'watch': settings['watch'], 'step_goal': settings['step_goal'],
        'vitals': {k: v for k, v in fmeas.latest(member).items() if not (minor and v['group'] == 'body')},
        'macros': macro_targets(member),
        'ticker': ticker(member, minor),
    })


def _suggestions(prof: dict, minor: bool, plan: dict | None) -> list[str]:
    if minor:
        return ['Give me a fun 15-minute workout', 'Help me get faster for my sport', 'What should I eat before a game?', 'Stretches for after practice']
    out = []
    if not plan:
        out.append('Build me a 12-week plan')
    if not (prof.get('equipment') or prof.get('gym_equipment')):
        out.insert(0, 'Here’s the equipment I have')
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
        'profile': {k: (v.isoformat() if isinstance(v, date) else v) for k, v in prof.items()} | {'equipment': equipment_text(row)},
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
        **_trainer_context(member, recent),
    }


def _trainer_context(member: str, recent: list) -> dict:
    """Where the program is (phase, week, what changes and why), today's readiness, and
    the latest debrief, so Coach Mavae answers like a trainer who knows the plan."""
    try:
        from .fitness_trainer import roadmap
        rm = roadmap(member)
    except Exception:                                  # the coach must still answer
        current_app.logger.exception('Coach context: roadmap failed')
        return {}
    out = {'readiness': rm.get('readiness'), 'weekly_checkin': rm.get('checkin')}
    pl = rm.get('plan')
    if pl:
        out['program'] = {'week': pl['week'], 'of_weeks': pl['weeks'], 'phase': pl['current']['name'], 'phase_focus': pl['current']['focus'],
                          'next_phase': pl['next']['name'] if pl.get('next') else None, 'target_zone_minutes_this_week': pl['zone_min_week'],
                          'changes_this_week': [f"{d['day']}: {c['why']}" for d in pl['days'] for c in d['changes']][:8]}
    g = rm.get('goal')
    if g:
        out['goal_line'] = {k: g.get(k) for k in ('title', 'unit', 'start', 'current', 'target', 'rate_week', 'needed_week', 'eta', 'status')}
    for w in recent:
        if w.debrief_json:
            out['last_debrief'] = {'date': w.started_at.date().isoformat() if w.started_at else None, 'workout': w.title, **json.loads(w.debrief_json)}
            break
    return out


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


# Coach replies can take minutes (a whole plan from the local model), longer than a web proxy
# will hold a request open. So the model call runs in a background thread: the POST waits up to
# COACH_WAIT seconds and otherwise returns a job id the page polls at /api/fitness/coach/job/<id>.
COACH_TIMEOUT = 330
COACH_WAIT = 20
_COACH_JOBS: dict[str, dict] = {}
_COACH_LOCK = threading.Lock()


def _coach_call(app, job: dict, member: str, message: str, conv_id, context: dict, history: list, url: str, key: str, who: dict) -> None:
    from . import mavae_conversations as convo
    started = time.time()
    # A request context of its own: helpers that peek at the session (admin checks) must not crash
    # here. Who is asking was worked out during the real request and comes in as `who`.
    with app.test_request_context('/api/fitness/coach', method='POST'):
        try:
            try:
                r = requests.post(f'{url}/api/hub/mavae/coach', json={**who, 'context': context, 'message': message, 'history': history},
                                  headers={'x-hub-key': key, 'User-Agent': 'HomeHub-Fitness/1'}, timeout=COACH_TIMEOUT)
                reply = r.json() if r.content else {}
            except requests.Timeout:
                app.logger.warning('Coach Mavae: no answer from MILLITOP after %ss', COACH_TIMEOUT)
                reply, r = {'error': 'timeout'}, None
            except (requests.RequestException, ValueError) as exc:
                app.logger.warning('Coach Mavae: MILLITOP call failed: %s', exc)
                reply, r = {'error': str(exc)}, None
            if not isinstance(reply, dict) or not reply.get('text'):
                said = str((reply or {}).get('error') or '') if isinstance(reply, dict) else ''
                status = r.status_code if r is not None else 0
                app.logger.warning('Coach Mavae: no reply text (HTTP %s, %.0fs): %s', status, time.time() - started, said[:300])
                if status == 404:
                    text = 'My coaching brain on MILLITOP needs its latest update before I can build plans. Deploy MILLITOP, then ask me again.'
                elif status in (401, 503):
                    text = 'Home Hub and MILLITOP aren’t connected for Coach Mavae (the bridge key doesn’t match). An admin can fix it in Mavae settings.'
                elif said == 'timeout':
                    text = f'That took longer than {COACH_TIMEOUT // 60} minutes, so I stopped. MILLITOP’s AI may be busy. Try again in a minute, or ask for something smaller (“one workout for today”).'
                else:
                    text = "I couldn't think that through just now. Give me a second and ask again?"
                job.update(done=True, result={'ok': True, 'text': text, 'choices': ['Build me one workout for today'], 'saved': '', 'failed': True})
                return
            text = str(reply['text'])[:4000]
            saved = _save_coach_output(member, reply)
            result = {'ok': True, 'text': text, 'choices': [str(c)[:60] for c in (reply.get('choices') or [])][:5],
                      'saved': ' · '.join(saved), 'mood': reply.get('mood')}
            conversation = convo.open_conversation(member, conv_id, 'hub')
            if conversation is not None:
                convo.save_exchange(conversation, member, message, {'text': text, 'mood': reply.get('mood')})
                result['conversation_id'] = conversation.id
            app.logger.info('Coach Mavae answered %s in %.0fs%s', member, time.time() - started, f" ({result['saved']})" if saved else '')
            job.update(done=True, result=result)
        except Exception:                                     # never leave the page waiting forever
            app.logger.exception('Coach Mavae job failed')
            db.session.rollback()
            job.update(done=True, result={'ok': True, 'text': "Something went wrong on my side. Please ask again.", 'choices': [], 'saved': '', 'failed': True})
        finally:
            db.session.remove()
            job['event'].set()


def _coach_answer(job: dict, wait: float):
    """The finished reply (and remembers the conversation), or a still-working note."""
    job['event'].wait(wait)
    if not job.get('done'):
        return jsonify({'ok': True, 'pending': True, 'job': job['id'], 'seconds': int(time.time() - job['started'])})
    result = dict(job['result'])
    if result.get('conversation_id'):
        session[f"fx_coach_{job['member']}"] = result.pop('conversation_id')
    return jsonify(result)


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
    url, key = _bridge()
    if not url or not key:
        return jsonify({'ok': True, 'text': "My coaching brain (MILLITOP) isn't connected right now. Your dashboard still works, so try me again soon!", 'choices': []})
    conv_id = session.get(f'fx_coach_{member}')
    conversation = convo.open_conversation(member, conv_id, 'hub')
    history = convo.history_for(conversation) if conversation is not None else []
    job = {'id': secrets.token_urlsafe(12), 'member': member, 'viewer': _viewer(), 'started': time.time(), 'done': False, 'event': threading.Event()}
    with _COACH_LOCK:
        for k in [k for k, j in _COACH_JOBS.items() if time.time() - j['started'] > 1800]:
            _COACH_JOBS.pop(k, None)
        _COACH_JOBS[job['id']] = job
    args = (current_app._get_current_object(), job, member, message, conversation.id if conversation is not None else None,
            _coach_context(member), history[-12:], url, key, _who(member))
    if current_app.testing and not current_app.config.get('COACH_THREADS'):
        _coach_call(*args)                                  # tests share one in-memory database
    else:
        threading.Thread(target=_coach_call, args=args, daemon=True, name='coach-mavae').start()
    return _coach_answer(job, COACH_WAIT)


@main_bp.route('/api/fitness/coach/job/<job_id>')
def api_fitness_coach_job(job_id: str):
    job = _COACH_JOBS.get(job_id)
    if not job or job.get('viewer') != _viewer():
        return jsonify({'ok': False, 'error': 'That answer is gone. Please ask again.'}), 404
    return _coach_answer(job, COACH_WAIT)
