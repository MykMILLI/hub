"""Coach Mavae as a personal trainer: program roadmap, progression, guided sessions, debrief,
goals overview, treadmill workouts, and the training rules themselves."""
import json
from datetime import date, datetime, timedelta

import pytest

from app import create_app, db
from app.blueprints import mavae as assistant
from app.models import FamilyMember, FitnessPlan, FitnessProfile, FitnessWeight, FitnessWorkout
from app.services import training as tr


@pytest.fixture()
def app(tmp_path, monkeypatch):
    app = create_app({
        'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
        'HOMEHUB_CONFIG': {'admin_name': 'Rachel', 'family_members': ['Rachel', 'Mykal', 'Avery']},
    })
    with app.app_context():
        db.create_all()
        db.session.add_all([FamilyMember(name='Rachel', role='admin', access_tier='immediate'),
                            FamilyMember(name='Mykal', role='admin', access_tier='immediate'),
                            FamilyMember(name='Avery', role='child', access_tier='immediate', birthday=date(2016, 4, 2))])
        db.session.commit()
    monkeypatch.setattr(assistant, '_bridge', lambda: ('', ''))
    return app


def signed_in(app, name):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


def _seed(app, weeks_in=5):
    """Mykal: 12-week plan started `weeks_in` weeks ago, weigh-ins trending down, a logged session."""
    start = date.today() - timedelta(weeks=weeks_in)
    today = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][date.today().weekday()]
    body = {'phase': 'Phase 1: Stabilization Endurance', 'days': [
        {'day': today, 'title': 'Upper A', 'kind': 'strength', 'exercises': [
            {'name': 'Warm-Up: Light Walking', 'sets': 5, 'reps': '5 minutes'},
            {'name': 'Goblet squat', 'sets': 3, 'reps': '10-12', 'cues': ['Chest up', 'Knees out']},
            {'name': 'Wall Push-Ups', 'sets': 3, 'reps': '10-15'}]}]}
    with app.app_context():
        db.session.add(FitnessProfile(member_name='Mykal', birth_date=date(1985, 1, 1), sex='male', units='imperial', height_cm=180,
                                      weight_kg=96, goal='lose_fat', goal_weight_kg=87, goal_date=date.today() + timedelta(weeks=14),
                                      experience='some', days_per_week=4))
        db.session.add(FitnessPlan(member_name='Mykal', kind='training', title='Lean & Strong', phase='Phase 1: Stabilization Endurance',
                                   starts_on=start, weeks=12, body_json=json.dumps(body), active=True))
        for i in range(6):
            db.session.add(FitnessWeight(member_name='Mykal', day=start + timedelta(weeks=i), kg=96 - 0.55 * i))
        db.session.add(FitnessWorkout(member_name='Mykal', kind='strength', title='Upper A', started_at=datetime.now() - timedelta(days=7), duration_min=45,
                                      sets_json=json.dumps([{'exercise': 'Goblet squat', 'reps': 12, 'weight_kg': 25 / 2.20462, 'rpe': 7}] * 3
                                                           + [{'exercise': 'Wall Push-Ups', 'reps': 15, 'weight_kg': None, 'rpe': 6}] * 3)))
        db.session.commit()


def test_rules_progression_and_phases():
    b = tr.classify({'name': 'Goblet squat', 'sets': 3, 'reps': '10-12'})
    hist = [{'day': date(2026, 12, 1), 'sets': [{'exercise': 'Goblet Squat', 'reps': 12, 'weight_kg': 25 / tr.LB, 'rpe': 7}] * 3}]
    p = tr.progression(b, hist)
    assert p['change'] == 'up' and '30 lb' in p['why']
    grind = [{'day': date(2026, 12, 1), 'sets': [{'exercise': 'Goblet squat', 'reps': 8, 'weight_kg': 30 / tr.LB, 'rpe': 9}] * 3}]
    assert tr.progression(b, grind)['change'] == 'down'
    push = tr.classify({'name': 'Wall Push-Ups', 'sets': 3, 'reps': '10-15'})
    lvl = tr.progression(push, [{'day': date(2026, 12, 1), 'sets': [{'exercise': 'wall push-ups', 'reps': 15, 'rpe': 6}] * 3}])
    assert lvl['change'] == 'level' and lvl['next_name'].startswith('Incline')
    warm = tr.classify({'name': 'Warm-Up: Light Walking', 'sets': 5, 'reps': '5 minutes'})
    assert warm['type'] == 'timed' and warm['seconds'] == 300 and warm['sets'] == 1      # not 5 × 5 minutes of reps × lb
    assert [(b['short'], b['start'], b['end']) for b in tr.program_blocks(12, 1)] == [
        ('Stabilization', 1, 4), ('Strength endurance', 5, 8), ('Deload', 9, 9), ('Muscle', 10, 12)]
    assert tr.zones_for(41)['target_from'] == round((208 - 0.7 * 41) * .8)


def test_roadmap_shows_phases_changes_and_the_goal_line(app):
    _seed(app)
    r = signed_in(app, 'Mykal').get('/api/fitness/roadmap').get_json()
    plan, goal = r['plan'], r['goal']
    assert plan['week'] == 6 and plan['current']['short'] == 'Strength endurance'
    assert [b['status'] for b in plan['blocks']][:2] == ['done', 'now']
    today = next(d for d in plan['days'] if d['status'] == 'today')
    assert {c['label'] for c in today['changes']} == {'heavier', 'level up'}
    assert goal['unit'] == 'lb' and goal['rate_week'] < 0 and goal['eta'] and goal['status'] in ('on_track', 'behind')
    assert goal['milestones'][0]['done']
    assert 'Strength endurance' in r['checkin'] or 'lift' in r['checkin']


def test_guided_session_has_cues_targets_and_minutes(app):
    _seed(app)
    c = signed_in(app, 'Mykal')
    plan = c.get('/api/fitness/roadmap').get_json()['plan']
    with app.app_context():
        day = json.loads(FitnessPlan.query.first().body_json)['days'][0]
    s = c.post('/api/fitness/session', json={'title': 'Upper A', 'kind': 'strength', 'exercises': day['exercises']}).get_json()
    kinds = [b['type'] for b in s['blocks']]
    assert kinds[0] == 'timed' and s['blocks'][0]['seconds'] == 300 and kinds[-1] == 'timed'   # warm-up and cool-down in minutes
    squat = next(b for b in s['blocks'] if b['name'] == 'Goblet squat')
    assert squat['cues'] == ['Chest up', 'Knees out'] and squat['progress']['change'] == 'up'
    assert round(squat['progress']['target_kg'] * 2.20462) == 30
    push = next(b for b in s['blocks'] if b.get('was') == 'Wall Push-Ups')
    assert push['name'].startswith('Incline') and push['easier'] and push['harder']
    assert s['zones']['goal_min'] == 12 and s['phase'] and plan


def test_workout_with_rpe_and_debrief(app):
    _seed(app)
    c = signed_in(app, 'Mykal')
    w = c.post('/api/fitness/workouts', json={'title': 'Upper A', 'kind': 'strength', 'duration_min': 40, 'zone_min': 6.5, 'avg_hr': 128,
                                              'sets': [{'exercise': 'Warm-Up: Light Walking', 'seconds': 300, 'distance_mi': 0.27},
                                                       {'exercise': 'Goblet squat', 'reps': 12, 'weight_kg': 13.6, 'rpe': 6}]}).get_json()
    assert w['workout']['sets'][0]['seconds'] == 300 and w['workout']['sets'][1]['rpe'] == 6 and w['workout']['zone_min'] == 6.5
    d = c.post('/api/fitness/debrief', json={'workout_id': w['workout']['id'], 'effort': 7, 'energy': 2, 'pain': True, 'pain_where': 'left knee'}).get_json()
    assert 'left knee' in d['recap'] and 'Low energy' in d['recap']
    assert signed_in(app, 'Rachel').post('/api/fitness/debrief', json={'workout_id': w['workout']['id'], 'effort': 3}).status_code == 404
    with app.app_context():
        from app.blueprints.fitness import _coach_context
        ctx = _coach_context('Mykal')
    assert ctx['last_debrief']['pain_where'] == 'left knee' and ctx['program']['phase']


def test_goals_overview_main_goal_and_habits(app):
    _seed(app)
    g = signed_in(app, 'Mykal').get('/api/fitness/goals/overview').get_json()
    assert g['main']['target'] == round(87 * 2.20462, 1) and g['main']['milestones']
    assert g['habits'][0]['name'] == '4 workouts a week'


def test_treadmill_library_paces_scenic_and_done(app):
    _seed(app)
    c = signed_in(app, 'Mykal')
    t = c.get('/api/fitness/treadmill').get_json()
    titles = [w['title'] for w in t['workouts']]
    assert 'Steady / Push / Sprint 30' in titles and '1-mile walk test' in titles
    assert all(s['mph'] <= 12 and s['incline'] <= 12 for w in t['workouts'] for s in w['segments'])
    assert c.post('/api/fitness/treadmill/scenic', json={'url': 'https://example.com/x'}).status_code == 400
    sc = c.post('/api/fitness/treadmill/scenic', json={'url': 'https://www.youtube.com/watch?v=abcdefghijk', 'title': 'Lake'}).get_json()
    assert sc['scenic'] == [{'id': 'abcdefghijk', 'title': 'Lake'}]
    done = c.post('/api/fitness/treadmill/done', json={'title': 'Steady / Push / Sprint 30', 'kind': 'running', 'seconds': 1800, 'distance_mi': 2.1,
                                                       'zone_min': 13, 'overrides': [{'zone': 'push', 'mph_delta': 0.6}, {'zone': 'push', 'mph_delta': 0.4}],
                                                       'mile_time_s': 900}).get_json()
    assert done['paces']['push'] == round(t['paces']['push'] + 0.25, 1) and 'push' in done['message'] and '15:00' in done['message']
    again = c.get('/api/fitness/treadmill').get_json()
    assert again['paces']['push'] == done['paces']['push'] and again['mile_tests'][0]['seconds'] == 900
    with app.app_context():
        w = FitnessWorkout.query.get(done['workout_id'])
        assert w.zone_min == 13 and round(w.distance_m) == round(2.1 * 1609.344)


def test_trainer_routes_need_sign_in_and_respect_kids(app):
    c = app.test_client()
    assert c.get('/api/fitness/roadmap').status_code == 401
    assert signed_in(app, 'Avery').get('/api/fitness/roadmap?member=Mykal').status_code == 403


def test_scripts_are_never_served_stale_after_a_deploy(app, monkeypatch):
    """Dec 6: the offline cache kept running the old treadmill script after a deploy."""
    page = signed_in(app, 'Mykal').get('/fitness?all=1').get_data(as_text=True)     # Mykal's /fitness is his Plan page now
    assert '/static/js/ifit_ble.js?v=' in page and '/static/js/fitness_treadmill.js?v=' in page
    monkeypatch.setenv('SW_CACHE_VERSION', 'dev')            # what the Docker image sets
    sw = app.test_client().get('/sw.js').get_data(as_text=True)
    assert '(js|css)' in sw                                  # scripts and styles: network first
    from app.blueprints import _STARTED
    assert _STARTED in sw                                     # a fresh cache name for every server start


def test_treadmill_activation_code_is_saved_encrypted(app):
    c = signed_in(app, 'Mykal')
    assert c.post('/api/fitness/treadmill/code', json={'code': 'abc'}).status_code == 400
    code = '04009624A83ACA68FC862ECC50F29250F49E26F4982AFAB84C16DE9C20E2A2A080020000'
    assert c.post('/api/fitness/treadmill/code', json={'code': code}).get_json()['saved']
    assert c.get('/api/fitness/treadmill').get_json()['activation_code'] == code.lower()
    with app.app_context():
        from app.models import FitnessTreadmill
        assert code.lower() not in (FitnessTreadmill.query.filter_by(member_name='Mykal').first().activation_code_enc or '')
    assert signed_in(app, 'Rachel').get('/api/fitness/treadmill').get_json()['activation_code'] == ''


def test_sports_bridge_for_millitop_tv(app, monkeypatch):
    from app.blueprints import drive_bridge
    from app.services import sports
    monkeypatch.setattr(drive_bridge, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    monkeypatch.setattr(sports, 'games_for', lambda follows, tz_offset_min=0, **k: [{'id': '1', 'state': 'pre', 'tv': ['ION'], 'teams': [], 'tz': tz_offset_min}])
    monkeypatch.setattr(sports, 'teams', lambda league, http=None: [{'id': '9', 'name': 'New York Liberty', 'abbr': 'NY', 'logo': '', 'color': ''}])
    c = app.test_client()                                     # no browser session: the key is the credential
    key = {'x-hub-key': 'k' * 30}
    assert c.post('/api/bridge/sports', json={'name': 'Mykal'}).status_code == 401
    assert c.post('/api/bridge/sports', json={'name': 'Nobody'}, headers=key).get_json()['found'] is False
    assert c.post('/api/bridge/sports', json={'name': 'mykal', 'action': 'follow', 'league': 'wnba', 'team_id': '9', 'team_name': 'New York Liberty'}, headers=key).get_json()['follows'][0]['team_id'] == '9'
    s = c.post('/api/bridge/sports', json={'name': 'Mykal Smith', 'action': 'scores', 'tz': 300}, headers=key).get_json()
    assert s['member'] == 'Mykal' and s['games'][0]['tz'] == 300
    assert signed_in(app, 'Mykal').get('/api/sports/leagues').get_json()['follows'][0]['name'] == 'New York Liberty'   # same list as Fitness
    t = c.post('/api/bridge/sports', json={'name': 'Mykal', 'action': 'teams', 'league': 'wnba'}, headers=key).get_json()
    assert t['teams'][0]['following'] is True


def test_tennis_players_and_their_matches():
    from datetime import datetime, timezone
    from app.services import sports
    sports._CACHE.clear()
    rankings = {'rankings': [{'ranks': [
        {'current': 1, 'athlete': {'id': '3126', 'displayName': 'Aryna Sabalenka', 'shortname': 'A. Sabalenka', 'flag': 'https://f/blr.png'}},   # rankings give the flag as a plain url
        {'current': 3, 'athlete': {'id': '5725', 'displayName': 'Coco Gauff', 'shortname': 'C. Gauff', 'headshot': {'href': 'https://h/gauff.png'}, 'flagAltText': 'USA'}}]}]}
    board = {'events': [{'shortName': 'Australian Open', 'groupings': [
        {'grouping': {'slug': 'womens-doubles'}, 'competitions': [{'id': 'd1', 'competitors': [{'id': '5725', 'type': 'team'}, {'id': '7', 'type': 'team'}]}]},
        {'grouping': {'slug': 'womens-singles'}, 'competitions': [
            {'id': 'm1', 'date': '2027-01-20T09:05Z', 'status': {'type': {'state': 'in', 'shortDetail': '3rd Set'}}, 'round': {'displayName': 'Round 2'},
             'broadcasts': [{'names': ['ESPN2']}], 'competitors': [
                {'id': '5725', 'order': 2, 'type': 'athlete', 'athlete': {'displayName': 'Coco Gauff', 'shortName': 'C. Gauff'}, 'linescores': [{'value': 6.0}, {'value': 6.0, 'tiebreak': 5}, {'value': 2.0}]},
                {'id': '999', 'order': 1, 'type': 'athlete', 'athlete': {'displayName': 'Someone Else', 'shortName': 'S. Else'}, 'linescores': [{'value': 4.0}, {'value': 7.0, 'tiebreak': 7}, {'value': 3.0}]}]},
            {'id': 'm2', 'date': '2027-01-20T11:00Z', 'status': {'type': {'state': 'pre'}}, 'competitors': [
                {'id': '1', 'order': 1, 'type': 'athlete', 'athlete': {'displayName': 'A'}}, {'id': '2', 'order': 2, 'type': 'athlete', 'athlete': {'displayName': 'B'}}]}]}]}]}

    class R:
        def __init__(self, d):
            self.status_code, self.d = 200, d

        def json(self):
            return self.d

    class Http:
        @staticmethod
        def get(url, params=None, headers=None, timeout=None):
            assert 'tennis/wta' in url
            return R(rankings if url.endswith('/rankings') else board)

    ps = sports.teams('wta', Http)
    assert [p['name'] for p in ps] == ['Aryna Sabalenka', 'Coco Gauff'] and ps[1]['logo'] == 'https://h/gauff.png' and ps[1]['rank'] == 3
    assert ps[0]['logo'] == 'https://f/blr.png'
    games = sports.games_for([{'league': 'wta', 'team_id': '5725'}], now=datetime(2027, 1, 20, 10, tzinfo=timezone.utc), http=Http)
    assert [g['id'] for g in games] == ['m1']                                             # her singles match only
    g = games[0]
    assert g['label'] == 'Australian Open · Round 2' and g['state'] == 'in' and g['tv'] == ['ESPN2']
    assert [(t['name'], t['score'], t['mine']) for t in g['teams']] == [('Someone Else', '4 7⁷ 3', False), ('Coco Gauff', '6 6⁵ 2', True)]
    assert {'wta', 'atp'} <= set(sports.BY_KEY) and sports.BY_KEY['wta'][4] is True               # WTA sits with the women's sports


def test_no_limit_on_teams_and_players_you_follow(app):
    c = signed_in(app, 'Mykal')
    for n in range(45):                                         # the old cap was 40
        r = c.post('/api/sports/follow', json={'league': 'wta' if n % 2 else 'nba', 'team_id': f'p{n}', 'name': f'Player {n}'})
        assert r.status_code == 200, r.get_json()
    assert len(c.get('/api/sports/leagues').get_json()['follows']) == 45


def test_shape_workout_gives_every_session_a_trainers_order():
    """Warm-up for today's moves -> main lift -> supersets -> finisher -> cool-down; a pull move when a
    day only pushes; treadmill segments for treadmill cardio."""
    ex = [{'name': 'Wall Push-Ups', 'sets': 3, 'reps': '10-15'}, {'name': 'Plank', 'sets': 3, 'reps': '30 seconds'},
          {'name': 'Dumbbell shoulder press', 'sets': 3, 'reps': '10-12'}, {'name': 'Goblet squat', 'sets': 3, 'reps': '10-12'},
          {'name': 'Romanian deadlift', 'sets': 3, 'reps': '10'}, {'name': 'Treadmill intervals', 'reps': '10 minutes'}]
    paces = {'walk': 3.0, 'steady': 4.2, 'push': 5.2, 'sprint': 6.5, 'incline': 1.0}
    s = tr.shape_workout([tr.classify(x) for x in ex], 'strength', None, paces)
    b = s['blocks']
    assert b[0]['section'] == 'warmup' and b[-1]['section'] == 'cooldown'
    assert any('squat' in c.lower() for c in b[0]['cues'])                         # the warm-up preps today's moves
    main = [x for x in b if x['section'] == 'main']
    assert main[0]['name'] == 'Goblet squat' and main[0]['label'] == 'A'          # compound lower-body lift first
    assert main[-1]['pattern'] == 'core'                                          # core last
    assert any(x['name'] == 'Band face pull' for x in main)                       # pushing balanced with a pull
    assert any(x.get('group') for x in main)                                      # 5+ moves: supersets
    fin = next(x for x in b if x['section'] == 'finisher')
    assert fin['treadmill'] and sum(x['secs'] for x in fin['treadmill']) == fin['seconds']
    rows = tr.outline(s)
    assert any('/' in r['label'] for r in rows) and s['minutes'] > 20


def test_track_run_is_in_the_treadmill_library():
    lib = tr.treadmill_workouts(tr.default_paces('some', 40))
    track = next(w for w in lib if w['id'] == 'track')
    assert track['track'] and track['minutes'] >= 60


def test_summary_outline_and_progress(app):
    _seed(app)
    c = signed_in(app, 'Mykal')
    today = c.get('/api/fitness/summary').get_json()['plan']['today']
    assert today['outline'][0]['section'] == 'warmup' and today['outline'][-1]['section'] == 'cooldown'
    assert today['minutes'] > 0
    p = c.get('/api/fitness/progress').get_json()
    assert p['ok'] and len(p['calendar']) >= 77
    squat = next(x for x in p['lifts'] if x['name'] == 'Goblet squat')
    assert squat['best'].startswith('12 × 25')
    assert signed_in(app, 'Avery').get('/api/fitness/progress?member=Mykal').status_code == 403
