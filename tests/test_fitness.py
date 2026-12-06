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


def test_exercise_search_works_without_wger(app):
    found = signed_in(app, 'Mykal').get('/api/fitness/exercises?q=goblet').get_json()['exercises']
    assert found[0]['name'] == 'Goblet squat'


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


def test_wger_link_checks_the_key_and_never_shows_it(app, monkeypatch):
    from app.services import wger_client
    monkeypatch.setattr(wger_client, 'check', lambda url, key: {'ok': key == 'good', 'username': 'mykal', 'error': 'wger said that API key is wrong.'})
    c = signed_in(app, 'Mykal')
    assert c.post('/api/fitness/settings', json={'action': 'wger_link', 'wger_url': 'http://192.168.1.36:8000', 'wger_key': 'bad'}).status_code == 400
    ok = c.post('/api/fitness/settings', json={'action': 'wger_link', 'wger_url': 'http://192.168.1.36:8000/', 'wger_key': 'good'}).get_json()
    assert ok['wger']['linked'] and ok['wger']['url'] == 'http://192.168.1.36:8000' and 'good' not in str(ok)
    with app.app_context():
        assert 'good' not in (FitnessProfile.query.filter_by(member_name='Mykal').first().wger_key_enc or 'good')
    pushed = []
    monkeypatch.setattr(wger_client, 'push_weight', lambda url, key, day, kg: pushed.append((url, key, kg)) or True)
    c.post('/api/fitness/weight', json={'kg': 98.0})
    assert pushed == [('http://192.168.1.36:8000', 'good', 98.0)]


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


def test_admin_connects_the_whole_family_to_wger(app, monkeypatch):
    from app.services import wger_client
    made = []
    monkeypatch.setattr(wger_client, 'check', lambda url, key: {'ok': key in {'admin-key', 'melody-key'}, 'username': 'mykal', 'error': 'bad key'})

    def register(url, admin_key, username, email, password):
        if username == 'melody':
            return {'ok': False, 'taken': True, 'error': 'taken'}
        made.append((username, email))
        return {'ok': True, 'token': f'tok-{username}'}
    monkeypatch.setattr(wger_client, 'register_user', register)
    assert signed_in(app, 'Melody').get('/api/fitness/family-wger').status_code == 403
    mykal = signed_in(app, 'Mykal')
    assert mykal.post('/api/fitness/family-wger', json={'action': 'connect_all'}).status_code == 400   # not set up yet
    saved = mykal.post('/api/fitness/family-wger', json={'action': 'save', 'wger_url': 'http://192.168.1.36:8000/', 'admin_key': 'admin-key'}).get_json()
    assert saved['ready'] and saved['url'] == 'http://192.168.1.36:8000'
    r = mykal.post('/api/fitness/family-wger', json={'action': 'connect_all'}).get_json()
    people = {p['name']: p for p in r['people']}
    assert people['Mykal']['linked'] and people['Rachel']['linked'] and people['Avery']['linked'] and people['Melody']['linked']
    assert people['Melody']['username'] == 'melody.hub'          # "melody" was taken in wger, so the next free name
    assert ('rachel', 'rachel@homehub.local') in made
    # Rachel never connected anything, but her weigh-ins now reach wger with her own key
    pushed = []
    monkeypatch.setattr(wger_client, 'push_weight', lambda url, key, day, kg: pushed.append(key) or True)
    signed_in(app, 'Rachel').post('/api/fitness/weight', json={'kg': 60.0})
    assert pushed == ['tok-rachel']
    s = signed_in(app, 'Rachel').get('/api/fitness/settings').get_json()
    assert s['wger']['linked'] and s['wger']['username'] == 'rachel' and s['is_admin'] is True
    again = mykal.post('/api/fitness/family-wger', json={'action': 'connect_all'}).get_json()
    assert again['message'].startswith('Everyone was already connected')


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
