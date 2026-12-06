"""Fitness: health profile, dashboard, workouts, custom workouts, the watch sync,
privacy between family members, and the kids' version."""
import io
from datetime import date, datetime, timedelta

import pytest
import requests

from app import create_app, db
from app.blueprints import mavae as assistant
from app.models import FamilyMember, FitnessDay, FitnessPlan, FitnessProfile, FitnessWorkout


@pytest.fixture()
def app(tmp_path, monkeypatch):
    app = create_app({
        'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
        'HOMEHUB_CONFIG': {'admin_name': 'Rachel', 'family_members': ['Rachel', 'Mykal', 'Melody', 'Avery']},
    })
    with app.app_context():
        db.create_all()
        db.session.add_all([
            FamilyMember(name='Rachel', role='admin', access_tier='immediate'),
            FamilyMember(name='Mykal', role='admin', access_tier='immediate'),
            FamilyMember(name='Melody', role='standard', access_tier='immediate'),
            FamilyMember(name='Avery', role='child', access_tier='immediate', birthday=date(2016, 4, 2)),
        ])
        db.session.commit()
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    return app


def signed_in(app, name):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


PROFILE = {'birth_date': '1986-06-01', 'sex': 'male', 'units': 'imperial', 'height_cm': 180, 'weight_kg': 100,
           'activity_level': 'light', 'goal': 'lose_fat', 'goal_weight_kg': 90, 'experience': 'regular', 'days_per_week': 4,
           'session_minutes': 45, 'equipment': 'dumbbells', 'parq': {'0': False, '5': False}, 'diet': 'balanced', 'meals_per_day': 3}


def test_profile_gives_resting_and_target_calories(app):
    c = signed_in(app, 'Mykal')
    first = c.get('/api/fitness/summary').get_json()
    assert first['profile']['complete'] is False and 'health profile' in first['coach']['greeting']
    preview = c.post('/api/fitness/profile/preview', json=PROFILE).get_json()['numbers']
    assert preview['bmr'] == round(10 * 100 + 6.25 * 180 - 5 * preview['age'] + 5)
    saved = c.post('/api/fitness/profile', json=PROFILE).get_json()['profile']
    assert saved['complete'] and saved['target_kcal'] < saved['tdee'] and saved['goal_label'] == 'Lose 22 lb'
    s = c.get('/api/fitness/summary').get_json()
    assert s['today']['resting_kcal'] <= s['profile']['bmr'] and len(s['week']) == 7
    assert s['weights'][-1]['kg'] == 100 and s['quote']['text']


def test_logging_a_workout_estimates_calories_and_counts_the_week(app):
    c = signed_in(app, 'Mykal')
    c.post('/api/fitness/profile', json=PROFILE)
    r = c.post('/api/fitness/workouts', json={'title': 'Legs', 'kind': 'strength', 'duration_min': 45, 'rpe': 7,
                                               'sets': [{'exercise': 'Squat', 'reps': 10, 'weight_kg': 60}] * 3}).get_json()
    assert r['ok'] and '3 sets' in r['message'] and r['workout']['calories'] == round(4.0 * 100 * 0.75)
    s = c.get('/api/fitness/summary').get_json()
    assert s['workouts_week'] == 1 and s['workouts'][0]['title'] == 'Legs' and s['streak'] >= 1
    assert s['today']['active_kcal'] == 300


def test_custom_workouts_save_edit_delete(app):
    c = signed_in(app, 'Mykal')
    assert c.post('/api/fitness/routines', json={'name': 'Upper', 'exercises': []}).status_code == 400
    r = c.post('/api/fitness/routines', json={'name': 'Upper', 'kind': 'strength', 'days': 'Mon',
                                               'exercises': [{'name': 'Bench press', 'sets': 4, 'reps': '8', 'rest_s': 90}]}).get_json()
    rid = r['routine']['id']
    c.post('/api/fitness/routines', json={'id': rid, 'name': 'Upper A', 'exercises': [{'name': 'Pull-up'}]})
    listed = c.get('/api/fitness/routines').get_json()['routines']
    assert [x['name'] for x in listed] == ['Upper A'] and listed[0]['exercises'][0]['sets'] == 3
    assert signed_in(app, 'Melody').post(f'/api/fitness/routines/{rid}/delete').status_code == 403
    assert c.post(f'/api/fitness/routines/{rid}/delete').get_json()['ok']


CATALOG_PAGE = {'count': 3, 'next': None, 'results': [
    {'uuid': 'aaa-1', 'category': {'name': 'Legs'}, 'muscles': [{'name': 'Quadriceps femoris', 'name_en': 'Quads'}],
     'muscles_secondary': [{'name': 'Gluteus maximus', 'name_en': 'Glutes'}], 'equipment': [{'name': 'Kettlebell'}],
     'images': [{'image': 'https://wger.de/media/exercise-images/1/goblet.png', 'is_main': True}],
     'license': {'short_name': 'CC-BY-SA 4'}, 'translations': [
         {'language': 1, 'name': 'Goblet-Kniebeuge', 'description': '<p>Deutsch</p>'},
         {'language': 2, 'name': 'Goblet Squat', 'description': '<p>Hold the bell at your chest.</p><p>Sit down between your knees.</p>',
          'aliases': [{'alias': 'KB squat'}], 'license_author': 'wger community'}]},
    {'uuid': 'bbb-2', 'category': {'name': 'Chest'}, 'muscles': [], 'equipment': [], 'images': [],
     'translations': [{'language': 2, 'name': 'Push-Up Plus', 'description': ''}]},
    {'uuid': 'ccc-3', 'category': {'name': 'Arms'}, 'translations': [{'language': 4, 'name': 'Only Spanish'}]},
]}


class Raw:
    def read(self, n=-1, decode_content=False):
        return b'\x89PNG picture'


class FakeHttp:
    """Stands in for wger.de: one catalog page and one picture."""
    def __init__(self):
        self.calls = []

    def get(self, url, params=None, timeout=None, headers=None, stream=False):
        self.calls.append(url)
        outer = self

        class R:
            status_code = 200
            headers = {'Content-Type': 'image/png'} if url.endswith('.png') else {'Content-Type': 'application/json'}
            raw = Raw()

            def json(self):
                return CATALOG_PAGE
        return R()


def test_exercise_search_works_before_the_library_is_loaded(app):
    found = signed_in(app, 'Mykal').get('/api/fitness/exercises?q=goblet').get_json()['exercises']
    assert found[0]['name'] == 'Goblet squat'


def test_exercise_library_loads_once_and_lives_in_the_hub(app):
    from app.services import exercise_library
    http = FakeHttp()
    st = exercise_library.load_catalog(app, http=http)
    assert st['done'] == 2 and st['images'] == 1 and not st['error']     # the Spanish-only entry is skipped
    exercise_library.load_catalog(app, http=http)                          # running it again updates, never duplicates
    c = signed_in(app, 'Mykal')
    lib = c.get('/api/fitness/library').get_json()
    assert lib['count'] == 2 and 'CC-BY-SA' in lib['credit']
    found = c.get('/api/fitness/exercises?q=goblet').get_json()['exercises']
    assert found[0]['name'] == 'Goblet Squat' and found[0]['muscles'] == 'Quads' and found[0]['equipment'] == 'Kettlebell'
    assert [f['name'].lower() for f in found].count('goblet squat') == 1   # the built-in twin isn't listed again
    assert any(f['name'] == 'Push-up' for f in c.get('/api/fitness/exercises?q=push').get_json()['exercises'])   # built-ins fill in
    assert c.get('/api/fitness/exercises?q=kb').get_json()['exercises'][0]['name'] == 'Goblet Squat'   # aliases count
    detail = c.get(f"/api/fitness/exercises/{found[0]['id']}").get_json()['exercise']
    assert detail['description'] == 'Hold the bell at your chest.\nSit down between your knees.' and 'wger community' in detail['credit']
    pic = c.get(found[0]['image'])
    assert pic.status_code == 200 and pic.data.startswith(b'\x89PNG')
    assert app.test_client().get(found[0]['image']).status_code in (302, 401, 404)
    assert signed_in(app, 'Melody').post('/api/fitness/library', json={}).status_code == 403   # only admins reload it


def test_routines_and_workouts_remember_library_exercises(app):
    c = signed_in(app, 'Mykal')
    r = c.post('/api/fitness/routines', json={'name': 'Legs', 'exercises': [{'name': 'Goblet Squat', 'ex_id': 7, 'sets': 3, 'reps': '10'}]}).get_json()
    assert r['routine']['exercises'][0]['ex_id'] == 7
    w = c.post('/api/fitness/workouts', json={'title': 'Legs', 'sets': [{'exercise': 'Goblet Squat', 'ex_id': '7', 'reps': 10}]}).get_json()
    assert w['workout']['sets'][0]['ex_id'] == 7


def test_privacy_own_data_and_parents_see_kids(app):
    melody, mykal, avery = signed_in(app, 'Melody'), signed_in(app, 'Mykal'), signed_in(app, 'Avery')
    assert melody.get('/api/fitness/summary?member=Mykal').status_code == 403      # another adult: no
    assert melody.get('/api/fitness/summary?member=Avery').status_code == 200      # a grown-up and a kid: yes
    assert avery.get('/api/fitness/summary?member=Mykal').status_code == 403
    assert 'Avery' in mykal.get('/api/fitness/summary').get_json()['members']
    assert app.test_client().get('/api/fitness/summary').status_code in (401, 403)


def test_kids_get_play_not_calories(app):
    avery = signed_in(app, 'Avery')
    saved = avery.post('/api/fitness/profile', json=PROFILE | {'birth_date': '2016-04-02', 'sex': 'female', 'weight_kg': 32,
                                                                 'height_cm': 135, 'goal': 'lose_fat', 'goal_weight_kg': 28}).get_json()['profile']
    assert saved['minor'] and saved['target_kcal'] is None and saved['goal'] == 'health' and saved['goal_weight_kg'] is None
    s = avery.get('/api/fitness/summary').get_json()
    assert s['is_child'] and s['weights'] == [] and s['meals'] is None and s['today']['eaten_kcal'] is None
    assert avery.post('/api/fitness/weight', json={'kg': 30}).status_code == 400
    assert avery.post('/api/fitness/goals', json={'title': 'Lose 5 lb', 'kind': 'weight'}).status_code == 400
    assert avery.post('/api/fitness/goals', json={'title': 'Juggle 20 times', 'kind': 'sport', 'start': 3, 'target': 20}).get_json()['ok']
    assert avery.get('/fitness').status_code == 200          # kids can open Fitness


def test_watch_sync_with_a_token(app):
    c = signed_in(app, 'Mykal')
    c.post('/api/fitness/profile', json=PROFILE)
    made = c.post('/api/fitness/settings', json={'action': 'watch_token'}).get_json()
    token = made['token']
    assert token.startswith('mvh_') and made['sync_url'].endswith('/api/health-sync') and made['watch']['linked']
    phone = app.test_client()
    assert phone.post('/api/health-sync', json={}).status_code == 401
    assert phone.post('/api/health-sync', json={}, headers={'Authorization': 'Bearer mvh_wrong'}).status_code == 401
    start = (datetime.now() - timedelta(hours=2)).replace(microsecond=0)
    body = {'workouts': [{'id': 'hc-1', 'type': 'EXERCISE_TYPE_RUNNING', 'start': start.isoformat(), 'end': (start + timedelta(minutes=34)).isoformat(),
                          'calories': 412, 'distance_m': 5240, 'avg_hr': 151}],
            'days': [{'date': date.today().isoformat(), 'steps': 9412, 'active_kcal': 742, 'resting_hr': 58, 'sleep_min': 432}],
            'weights': [{'date': date.today().isoformat(), 'kg': 99.2}]}
    hdr = {'Authorization': f'Bearer {token}'}
    first = phone.post('/api/health-sync', json=body, headers=hdr).get_json()
    again = phone.post('/api/health-sync', json=body, headers=hdr).get_json()
    assert first['workouts_added'] == 1 and again['workouts_added'] == 0 and again['workouts_updated'] == 1
    s = c.get('/api/fitness/summary').get_json()
    w = s['workouts'][0]
    assert w['source'] == 'watch' and w['kind'] == 'running' and w['duration_min'] == 34 and w['title'].endswith('run')
    assert s['today']['steps'] == 9412 and s['today']['active_kcal'] == 742 and s['today']['synced_at']
    assert c.post('/api/fitness/settings', json={'action': 'watch_revoke'}).get_json()['watch']['linked'] is False
    assert phone.post('/api/health-sync', json=body, headers=hdr).status_code == 401


def test_phone_sync_gets_through_when_sign_in_is_required(app):
    """The real Hub uses Supabase sign-in, which used to turn the app away before its code was checked."""
    app.config['HOMEHUB_CONFIG']['supabase'] = {'auth_enabled': True}
    c = signed_in(app, 'Mykal')
    made = c.post('/api/fitness/settings', json={'action': 'watch_token', 'origin': 'http://localhost'}).get_json()
    assert made['server'] == 'http://localhost' and '/connect/mavae-phone?' in made['link'] and 'code=mvh_' in made['link']
    phone = app.test_client()
    hdr = {'Authorization': f"Bearer {made['token']}", 'X-Mavae-App': '1.1.0', 'X-Mavae-Device': 'samsung SM-S928U'}
    ok = phone.post('/api/health-sync', json={'days': [{'date': date.today().isoformat(), 'steps': 1200}]}, headers=hdr)
    assert ok.status_code == 200 and ok.get_json()['member'] == 'Mykal'
    bad = phone.post('/api/health-sync', json={}, headers={'Authorization': 'Bearer mvh_old_code_1234'})
    assert bad.status_code == 401 and bad.get_json()['reason'] == 'unknown_code'
    assert phone.post('/api/health-sync/report', json={'stage': 'health_connect', 'message': 'Permission denied'}, headers=hdr).get_json()['ok']
    # the pairing page a scanned QR opens works signed out and hands the code to the app
    page = phone.get('/connect/mavae-phone?server=http://localhost&code=' + made['token'])
    assert page.status_code == 200 and b'intent://connect?' in page.data and b'package=net.millitop.mavae_health' in page.data
    assert phone.get('/api/fitness/sync-log').status_code == 401
    log = c.get('/api/fitness/sync-log').get_json()['log']
    reasons = [x['reason'] for x in log]
    assert any(r.startswith('Synced 0 new') and '1 days' in r for r in reasons)
    assert any('not recognised' in r for r in reasons)                       # admins also see codes nobody owns
    assert any(r.startswith('health_connect: Permission denied') for r in reasons)
    synced = next(x for x in log if x['ok'] and x['kind'] == 'sync')
    assert synced['device'] == 'samsung SM-S928U' and synced['app'] == '1.1.0' and synced['code'] == made['token'][-4:]
    assert c.get('/fitness/connect-phone').status_code == 200


def test_phone_sync_gets_past_every_sign_in_check(app, monkeypatch):
    """Tests normally skip the module-permission check; turn it on like the real Hub."""
    from app.blueprints import auth as auth_bp
    cfg = app.config['HOMEHUB_CONFIG']
    cfg['supabase'] = {'auth_enabled': True}
    c = signed_in(app, 'Mykal')
    token = c.post('/api/fitness/settings', json={'action': 'watch_token', 'origin': 'http://localhost'}).get_json()['token']
    monkeypatch.setattr(auth_bp, 'load_config', lambda: cfg)
    app.config['TESTING'] = False
    try:
        phone = app.test_client()
        ok = phone.post('/api/health-sync', json={'days': []}, headers={'Authorization': f'Bearer {token}'})
        assert ok.status_code == 200, ok.get_data(as_text=True)
        assert phone.post('/api/health-sync/report', json={'stage': 'x', 'message': 'y'}).status_code == 200
        assert phone.get('/connect/mavae-phone?code=' + token).status_code == 200
        assert phone.get('/api/fitness/sync-log').status_code == 401          # everything else still needs sign-in
    finally:
        app.config['TESTING'] = True


def test_coach_saves_the_plan_she_makes(app, monkeypatch):
    c = signed_in(app, 'Mykal')
    c.post('/api/fitness/profile', json=PROFILE)
    sent = []
    today = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][date.today().weekday()]

    class Reply:
        content = b'x'

        def json(self):
            return {'text': 'Here is your 12-week plan!', 'choices': ['Plan my meals'], 'mood': 'excited',
                    'plan': {'kind': 'training', 'title': 'Fat loss · 12 weeks', 'phase': 'Phase 1: Stabilization Endurance', 'weeks': 12,
                             'body': {'days': [{'day': today, 'title': 'Full body', 'focus': 'Stability', 'minutes': 40,
                                                'exercises': [{'name': 'Ball wall squat', 'sets': 2, 'reps': '15', 'tempo': '4/2/1', 'rest_s': 45}]}]}}}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.append((url, json))
        return Reply()
    monkeypatch.setattr(requests, 'post', fake_post)
    r = c.post('/api/fitness/coach', json={'message': 'Build me a 12-week plan'}).get_json()
    assert r['text'] == 'Here is your 12-week plan!' and 'training plan' in r['saved']
    url, body = sent[-1]
    assert url.endswith('/api/hub/mavae/coach') and body['context']['profile']['target_kcal'] and body['message'].startswith('Build')
    plan = c.get('/api/fitness/summary').get_json()['plan']
    assert plan['phase'].startswith('Phase 1') and plan['today']['exercises'][0]['tempo'] == '4/2/1'
    with app.app_context():
        assert FitnessPlan.query.filter_by(member_name='Mykal', active=True).count() == 1


def test_motivation_wall_photos(app):
    c = signed_in(app, 'Mykal')
    assert c.post('/api/fitness/photos', data={'photo': (io.BytesIO(b'x'), 'a.exe')}, content_type='multipart/form-data').status_code == 400
    ok = c.post('/api/fitness/photos', data={'photo': (io.BytesIO(b'\x89PNG fake'), 'race.png'), 'caption': 'Race day'},
                content_type='multipart/form-data').get_json()
    assert ok['ok']
    photo = c.get('/api/fitness/summary').get_json()['photos'][0]
    assert photo['caption'] == 'Race day' and c.get(photo['url']).status_code == 200
    assert app.test_client().get(photo['url']).status_code in (302, 401, 404)


def test_connect_settings_have_no_outside_accounts(app):
    s = signed_in(app, 'Rachel').get('/api/fitness/settings').get_json()
    assert 'wger' not in s and s['is_admin'] is True and s['watch']['linked'] is False


def test_android_app_upload_and_download(app):
    rachel, melody = signed_in(app, 'Rachel'), signed_in(app, 'Melody')
    assert melody.get('/api/mavae/android').get_json()['available'] is False
    assert melody.get('/download/mavae-android').status_code == 404
    apk = b'PK\x03\x04' + b'x' * 2000
    assert melody.post('/api/mavae/android', data={'apk': (io.BytesIO(apk), 'Mavae.apk')}, content_type='multipart/form-data').status_code == 403
    assert rachel.post('/api/mavae/android', data={'apk': (io.BytesIO(b'not an app'), 'Mavae.apk')}, content_type='multipart/form-data').status_code == 400
    up = rachel.post('/api/mavae/android', data={'apk': (io.BytesIO(apk), 'MavaeHealth.apk')}, content_type='multipart/form-data').get_json()
    assert up['available'] and up['url'] == '/download/mavae-android'
    got = melody.get('/download/mavae-android')
    assert got.status_code == 200 and got.data == apk and got.mimetype == 'application/vnd.android.package-archive'
    assert app.test_client().get('/download/mavae-android').status_code in (302, 401)
    assert melody.get('/download/mavae-android/qr.png').data[:4] == b'\x89PNG'
