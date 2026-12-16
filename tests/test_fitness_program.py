"""Fitness › Plan: a trainer's program continued in Home Hub, with Coach Mavae kept to its rules."""
import json
from datetime import date, timedelta

import pytest

from app import create_app, db
from app.models import FamilyMember, FitnessMeasure, FitnessPlan, FitnessWeight
from app.services import trainer_program as tp

PROGRAM = {
    'style': 'trainer', 'sets': 3, 'reps_by_week': ['12', '10', '8', '6-8'], 'warmup': '10 min treadmill walk',
    'cardio': {'days': ['Wed', 'Fri', 'Sun'], 'minutes': 30, 'hr_low': 120, 'hr_high': 130}, 'weigh_in': 'Mon',
    'rules': {'avoid': ['At Home Leg Extension'], 'no_spine_loading': True},
    'swaps': {'At Home Leg Extension': 'Leg Extension (machine)'},
}


def block(starts):
    def day(dow, title, moves):
        return {'day': dow, 'title': title, 'exercises': [{'label': chr(65 + i), 'name': m} for i, m in enumerate(moves)]}
    return {'name': 'Test', 'starts': starts, 'weeks': 4, 'days': [
        day('Mon', 'Upper', ['Banded Lat Pull Down', '45 Degree Row', 'Lateral Raises', 'Dumbbell Flies', 'Flat Dumbbell Bench Press']),
        day('Tue', 'Lower', ['At Home Leg Extension', 'Squats, dumbbells', 'Stationary Lunges', 'Stability Ball Froggies', 'Single Leg Calf Raise Holding Dumbbells']),
        day('Thu', 'Upper 2', ['Overhead press, seated', 'Single arm row', 'Banded Tricep Pushdown', 'PJR Pullovers', 'Banded Curls']),
        day('Sat', 'Lower 2', ['Romanian Deadlift', 'Hip thrusts, weighted', 'Walking lunges', 'Stability Ball Hamstring Curl', 'Single Leg Calf Raise Holding Dumbbells'])]}


def monday(offset_weeks=0):
    t = date.today()
    return t - timedelta(days=t.weekday()) + timedelta(weeks=offset_weeks)


def test_reps_drop_each_week_and_the_weight_climbs():
    prog = dict(PROGRAM, blocks=[block('2026-12-07')])
    assert [tp.day_plan(prog, date(2026, 12, 7) + timedelta(weeks=w))['reps'] for w in range(4)] == ['12', '10', '8', '6-8']
    assert tp.day_plan(prog, date(2027, 1, 4))['light'] is True                     # a 5th week: lighter
    tue = tp.day_plan(prog, date(2026, 12, 8))
    assert tue['exercises'][0] == {'label': 'A', 'name': 'Leg Extension (machine)', 'was': 'At Home Leg Extension'}
    assert tp.day_plan(prog, date(2026, 12, 9))['kind'] == 'cardio'
    assert tp.day_plan(prog, date(2026, 12, 7))['weigh_in'] is True
    hit = {'reps': '12', 'sets': [{'weight': 15, 'reps': 12}] * 3}
    assert tp.suggest(prog, 'Flat Dumbbell Bench Press', '10', hit)['weight'] == 20
    assert tp.suggest(prog, 'Lateral Raises', '10', {'reps': '12', 'sets': [{'weight': 10, 'reps': 12}] * 3})['weight'] == 12.5
    short = {'reps': '10', 'sets': [{'weight': 20, 'reps': 10}, {'weight': 20, 'reps': 9}, {'weight': 20, 'reps': 8}]}
    assert tp.suggest(prog, 'Flat Dumbbell Bench Press', '8', short)['weight'] == 20
    assert tp.suggest(prog, 'Squats, dumbbells', '12', None)['weight'] == 25                # her starting point
    assert tp.suggest(prog, 'Banded Lat Pull Down', '12', None)['unit'] == 'band'
    assert tp.suggest(prog, 'Squats, dumbbells', '10', {'reps': '12', 'sets': [{'weight': 55, 'reps': 12}] * 3})['weight'] == 55


def test_coach_mavae_stays_inside_the_rules():
    prog = dict(PROGRAM, blocks=[block('2026-12-07')])
    assert tp.allowed(prog, 'At Home Leg Extension')[0] is False
    assert tp.allowed(prog, 'Barbell Back Squat')[0] is False                                # loads the spine
    assert tp.allowed(prog, 'Kettlebell Swings')[0] is False                                # not in her list
    assert 'Goblet Squat, heels elevated' in tp.swap_options(prog, 'Squats, dumbbells')
    # a swap stays inside the move's family (some squat-pattern moves also sit in 'quad', so check membership, not family_of)
    assert all(m in tp.FAMILIES['squat'] for m in tp.swap_options(prog, 'Squats, dumbbells'))
    assert tp.validate_block(prog, block('2027-01-04')) == []
    bad = block('2027-01-04')
    bad['days'][1]['exercises'].append({'label': 'G', 'name': 'Barbell Back Squat'})
    bad['days'] = bad['days'][:3]
    problems = tp.validate_block(prog, bad)
    assert any('loads your spine' in p for p in problems) and any('3 training days' in p for p in problems)


@pytest.fixture()
def app(tmp_path):
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
                      'HOMEHUB_CONFIG': {'admin_name': 'Mykal', 'family_members': ['Mykal', 'Rachel']}})
    with app.app_context():
        db.create_all()
        for n in ('Mykal', 'Rachel'):
            db.session.add(FamilyMember(name=n, role='admin', access_tier='immediate'))
        db.session.add(FitnessPlan(member_name='Rachel', kind='training', title="Rachel's plan", active=True, weeks=4,
                                   body_json=json.dumps(dict(PROGRAM, blocks=[block(monday(-1).isoformat())]))))
        db.session.commit()
    return app


def signed_in(app, name):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


def test_her_week_a_workout_logged_and_next_weeks_weights(app):
    c = signed_in(app, 'Rachel')
    week = c.get('/api/fitness/program').get_json()
    assert week['program']['week'] == 2 and week['program']['reps'] == '10'
    assert [d['kind'] for d in week['upcoming']].count('strength') == 4
    last_mon = monday(-1).isoformat()
    s = c.get(f'/api/fitness/program/session?date={last_mon}').get_json()['day']
    assert s['reps'] == '12' and s['exercises'][4]['suggest']['weight'] == 15
    ok = c.post('/api/fitness/program/log', json={'date': last_mon, 'exercises': [
        {'name': 'Flat Dumbbell Bench Press', 'label': 'E', 'feel': 'Good', 'sets': [{'weight': 15, 'reps': 12}] * 3},
        {'name': 'Kettlebell Swings', 'sets': [{'weight': 30, 'reps': 10}]}]}).get_json()
    assert ok['sets'] == 3                                                                   # moves not in the day are ignored
    this_mon = monday(0).isoformat()
    s2 = c.get(f'/api/fitness/program/session?date={this_mon}').get_json()['day']
    bench = next(e for e in s2['exercises'] if e['name'] == 'Flat Dumbbell Bench Press')
    assert bench['last']['sets'][0] == {'weight': 15, 'reps': 12} and bench['suggest']['weight'] == 20
    assert signed_in(app, 'Mykal').get('/api/fitness/program?member=Rachel').status_code == 403     # her plan is hers


def test_swaps_follow_the_rules_and_weigh_in_saves(app):
    c = signed_in(app, 'Rachel')
    tue = (monday(0) + timedelta(days=1)).isoformat()
    bad = c.post('/api/fitness/program/swap', json={'name': 'Squats, dumbbells', 'to': 'Barbell Back Squat', 'date': tue})
    assert bad.status_code == 400 and 'spine' in bad.get_json()['error']
    assert c.post('/api/fitness/program/swap', json={'name': 'Squats, dumbbells', 'to': 'Bulgarian Split Squat', 'date': tue}).get_json()['ok']
    names = [e['name'] for e in c.get(f'/api/fitness/program/session?date={tue}').get_json()['day']['exercises']]
    assert 'Bulgarian Split Squat' in names and 'Squats, dumbbells' not in names
    other_tue = (monday(-1) + timedelta(days=1)).isoformat()                                  # today only
    assert 'Squats, dumbbells' in [e['name'] for e in c.get(f'/api/fitness/program/session?date={other_tue}').get_json()['day']['exercises']]
    assert c.post('/api/fitness/program/swap', json={'name': 'Stationary Lunges', 'to': 'Step Ups, dumbbells', 'permanent': True, 'avoid': True}).get_json()['ok']
    nxt = monday(3)
    assert c.post('/api/fitness/program/block', json={'block': dict(block(nxt.isoformat()), name='Next')}).get_json()['ok']
    later_tue = (nxt + timedelta(days=1)).isoformat()                                          # the swap holds in new blocks too
    assert 'Step Ups, dumbbells' in [e['name'] for e in c.get(f'/api/fitness/program/session?date={later_tue}').get_json()['day']['exercises']]
    broken = dict(block((monday(7)).isoformat()), name='Bad')
    broken['days'][0]['exercises'].append({'label': 'F', 'name': 'Conventional Deadlift'})
    r = c.post('/api/fitness/program/block', json={'block': broken})
    assert r.status_code == 400 and r.get_json()['problems']
    assert c.post('/api/fitness/program/weighin', json={'weight_lb': 150, 'waist_in': 30}).get_json()['ok']
    with app.app_context():
        assert round(FitnessWeight.query.filter_by(member_name='Rachel').first().kg / 0.45359237) == 150
        assert FitnessMeasure.query.filter_by(member_name='Rachel', kind='waist_cm').first().value == 76.2


def test_rachels_bundled_plan_checks_out():
    import os
    path = os.path.join(os.path.dirname(__file__), '..', 'app', 'fitness_programs', 'rachel.json')
    prog = json.load(open(path, encoding='utf-8'))
    assert prog['member'] == 'Rachel' and prog['style'] == 'trainer'
    for b in prog['blocks']:
        assert tp.validate_block(prog, b) == [], b['name']


# ---------------------------------------------------------------- Mykal's athletic-return program (Dec 2026)
def _mykal():
    import os
    path = os.path.join(os.path.dirname(__file__), '..', 'app', 'fitness_programs', 'mykal.json')
    return json.load(open(path, encoding='utf-8'))


def test_mykals_program_follows_his_guardrails():
    prog = _mykal()
    assert prog['member'] == 'Mykal' and prog['style'] == 'trainer' and prog['version'] >= 1
    text = json.dumps(prog).lower()
    meals_text = json.dumps(prog['meals']['days']).lower()
    for allergen in ('broccoli', 'almond', 'walnut', 'cashew', 'pecan', 'pistachio', 'trail mix', 'pesto', 'peanut'):
        assert allergen not in meals_text, allergen                    # his profile: tree nuts, broccoli
    target = 1790 * 1.55                                               # the app's sport/moderate burn for him
    for d in prog['meals']['days']:
        kcal = sum(m['kcal'] for m in d['meals']); protein = sum(m['protein_g'] for m in d['meals'])
        assert kcal >= target * 0.9, d['day']                          # Mavae: never more than 10% under the target
        assert protein >= 127, d['day']                                # at least the app's protein
    assert 'crash' not in text and 'detox' not in text
    week1 = [tp.day_plan(prog, date(2026, 12, 16) + timedelta(days=i)) for i in range(7)]
    assert [d['kind'] for d in week1].count('strength') == 4 and all(d.get('daily') for d in week1)
    sat = next(d for d in week1 if d['dow'] == 'Sat')
    assert {e['name'] for e in sat['exercises'] if e['name'].startswith('Test:')}                # baseline tests in week 1
    thu = next(d for d in week1 if d['dow'] == 'Thu')
    assert thu['exercises'][0]['sets'] == 2                                                   # week 1 eases in
    assert tp.day_plan(prog, date(2026, 12, 24))['exercises'][0]['sets'] == 3                 # week 2: 3 sets
    assert next(d for d in week1 if d['dow'] == 'Tue')['treadmill'] == 'mile'                # baseline walk test
    light = tp.day_plan(prog, date(2027, 2, 8))                                              # week 8
    assert light['light'] is True and light['exercises'][0]['sets'] == 2
    first_sprint = tp.day_plan(prog, date(2027, 1, 19))
    assert 'Checkpoint' in first_sprint['exercises'][0]['note']                              # sprints only after the checks
    assert tp.suggest(prog, 'Goblet Box Squat', '12', {'reps': '12', 'sets': [{'weight': 50, 'reps': 12}] * 3},
                      ex={'load': 'dumbbell'})['weight'] == 50                                # his dumbbells stop at 50
    assert tp.suggest(prog, 'Barbell Back Squat', '8', {'reps': '8', 'sets': [{'weight': 95, 'reps': 8}] * 3},
                      ex={'load': 'barbell'})['weight'] == 105


def test_mykal_ticks_the_dog_walk_and_sees_his_meals(app, monkeypatch):
    from app.blueprints import fitness_program as fp
    prog = _mykal()
    start = monday(-1)
    for i, b in enumerate(prog['blocks']):
        b['starts'] = (start + timedelta(weeks=4 * i)).isoformat()
    monkeypatch.setattr(fp, '_bundled', lambda member: json.loads(json.dumps(prog)) if member == 'Mykal' else None)
    c = signed_in(app, 'Mykal')
    assert c.get('/fitness').headers['Location'].endswith('/fitness/plan')
    week = c.get('/api/fitness/program').get_json()
    assert week['program']['week'] == 2 and week['program']['has_meals'] and 'Phase 1' in week['program']['phase']
    today = date.today().isoformat()
    assert week['upcoming'][0]['daily'][0]['key'] == 'dog_walk' and week['upcoming'][0]['checked'] == []
    r = c.post('/api/fitness/program/check', json={'date': today, 'key': 'dog_walk'}).get_json()
    assert r['checked'] == ['dog_walk']
    assert c.get('/api/fitness/program').get_json()['upcoming'][0]['checked'] == ['dog_walk']
    assert c.post('/api/fitness/program/check', json={'date': today, 'key': 'laundry'}).status_code == 400
    assert c.post('/api/fitness/program/check', json={'date': (date.today() + timedelta(days=1)).isoformat(), 'key': 'dog_walk'}).status_code == 400
    assert c.get('/api/fitness/program/week').get_json()['daily'][0]['done'] >= 0
    m = c.get('/api/fitness/program/meals').get_json()
    assert m['program_week'] == 2 and m['habit']['from_week'] == 1 and len(m['meals']['days']) == 7
    tue = (start + timedelta(weeks=1, days=1)).isoformat()                                   # this week's Tuesday
    s = c.get(f'/api/fitness/program/session?date={tue}').get_json()['day']
    assert s['treadmill'] == '12330' and s['exercises'][0]['sets'] == 2                     # week 2: 12-3-30, ladder 2 sets
    thu = (start + timedelta(weeks=1, days=3)).isoformat()
    s = c.get(f'/api/fitness/program/session?date={thu}').get_json()['day']
    press = s['exercises'][0]
    assert press['reps'] == '12' and press['suggest']['weight'] == 35 and press['cues']
    ok = c.post('/api/fitness/program/log', json={'date': thu, 'exercises': [
        {'name': 'Dumbbell Floor Press', 'sets': [{'weight': 35, 'reps': 12}] * 3}]}).get_json()
    assert ok['sets'] == 3

    # A newer version of his program file arrives: his ticks and swaps stay.
    c.post('/api/fitness/program/swap', json={'name': 'Dumbbell RDL', 'to': 'Barbell RDL', 'permanent': True})
    prog2 = json.loads(json.dumps(prog)); prog2['version'] = prog['version'] + 1; prog2['title'] = 'Mykal v2'
    monkeypatch.setattr(fp, '_bundled', lambda member: json.loads(json.dumps(prog2)) if member == 'Mykal' else None)
    again = c.get('/api/fitness/program').get_json()
    assert again['program']['title'] == 'Mykal v2' and again['upcoming'][0]['checked'] == ['dog_walk']
    with app.app_context():
        body = json.loads(FitnessPlan.query.filter_by(member_name='Mykal', active=True).first().body_json)
        assert body['swaps'] == {'Dumbbell RDL': 'Barbell RDL'} and body['version'] == prog['version'] + 1
