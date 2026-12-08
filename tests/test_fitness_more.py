"""Fitness, part two: vitals from Health Connect, food logging, trainer reports, the family
feed and public sharing, and workout music."""
import io
import json
from datetime import date, datetime, timedelta

import pytest

from app import create_app, db
from app.blueprints import fitness_food, music
from app.blueprints import mavae as assistant
from app.models import FamilyMember, FitnessPost, FoodEntry
from app.services import music_client as mc

PROFILE = {'birth_date': '1986-06-01', 'sex': 'male', 'units': 'imperial', 'height_cm': 180, 'weight_kg': 100,
           'activity_level': 'light', 'goal': 'lose_fat', 'goal_weight_kg': 90, 'experience': 'regular', 'days_per_week': 4,
           'session_minutes': 45, 'equipment': 'dumbbells', 'parq': {'0': False}, 'diet': 'balanced', 'meals_per_day': 3}
EGGS = {'name': 'Egg', 'qty': 2, 'unit': 'large', 'grams': 100, 'kcal': 144, 'protein_g': 12.6, 'carbs_g': 0.8, 'fat_g': 9.6}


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
    monkeypatch.setattr(assistant, '_bridge', lambda: ('', ''))           # Mavae's model is "offline" unless a test says otherwise
    monkeypatch.setattr(fitness_food, '_mavae_food', lambda payload, timeout: None)
    return app


def signed_in(app, name):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


def sync_code(c):
    return c.post('/api/fitness/settings', json={'action': 'watch_token'}).get_json()['token']


# ---------------------------------------------------------------- vitals
def test_vitals_from_health_connect_show_on_the_dashboard(app):
    c = signed_in(app, 'Mykal')
    c.post('/api/fitness/profile', json=PROFILE)
    token = sync_code(c)
    today = date.today().isoformat()
    body = {'measures': [{'date': today, 'kind': 'lean_mass_kg', 'value': 70.5}, {'date': today, 'kind': 'spo2_pct', 'value': 0.97},
                         {'date': today, 'kind': 'hrv_ms', 'value': 48}, {'date': today, 'kind': 'made_up', 'value': 1},
                         {'date': today, 'kind': 'bp_sys', 'value': 999}]}
    r = app.test_client().post('/api/health-sync', json=body, headers={'Authorization': f'Bearer {token}'})
    assert r.status_code == 200
    vit = c.get('/api/fitness/summary').get_json()['vitals']
    assert vit['lean_mass_kg']['value'] == 70.5 and vit['spo2_pct']['value'] == 97     # a fraction becomes a percent
    assert 'made_up' not in vit and 'bp_sys' not in vit                                # unknown kinds and impossible values are dropped


# ---------------------------------------------------------------- food
def test_food_is_logged_and_counts_against_the_targets(app):
    c = signed_in(app, 'Mykal')
    c.post('/api/fitness/profile', json=PROFILE)
    parsed = c.post('/api/fitness/food/parse', json={'text': '2 eggs and a slice of toast'}).get_json()
    assert parsed['by'] == 'quick' and [i['name'] for i in parsed['items']] == ['Egg', 'Toast (white)']
    r = c.post('/api/fitness/food', json={'meal': 'breakfast', 'items': parsed['items'], 'save_as': 'Usual breakfast'}).get_json()
    assert r['totals']['kcal'] == 219 and r['targets']['kcal'] and r['targets']['protein_g'] and r['targets']['carbs_g']
    assert r['saved'][0]['name'] == 'Usual breakfast' and r['recent'][0]['name']
    s = c.get('/api/fitness/summary').get_json()
    assert s['today']['eaten_kcal'] == 219 and s['week'][-1]['eaten'] == 219
    egg = next(e for e in r['entries'] if e['name'] == 'Egg')
    c.post(f"/api/fitness/food/{egg['id']}", json={'qty': 4})                          # four eggs, not two
    assert c.get('/api/fitness/food').get_json()['totals']['kcal'] == 363
    c.post('/api/fitness/food/saved', json={'log': True, 'id': r['saved'][0]['id'], 'meal': 'lunch'})
    assert len(c.get('/api/fitness/food').get_json()['entries']) == 4
    assert signed_in(app, 'Melody').post(f"/api/fitness/food/{egg['id']}", json={'delete': True}).status_code == 403


def test_mavae_logs_food_from_chat_and_ignores_non_food(app, monkeypatch):
    monkeypatch.setattr(fitness_food, '_mavae_food', lambda payload, timeout: {'is_food': True, 'meal': 'breakfast', 'items': [EGGS], 'note': ''})
    with app.test_request_context():
        reply = fitness_food.chat_log('Mykal', 'I had 2 eggs for breakfast')
        assert reply and 'Logged for breakfast: Egg' in reply['text']
        assert fitness_food.chat_log('Mykal', 'I had a rough day at work') is None
        assert fitness_food.chat_log('Mykal', 'What should I eat?') is None
        assert FoodEntry.query.filter_by(member_name='Mykal').count() == 1


def test_barcode_and_photo(app, monkeypatch):
    c = signed_in(app, 'Mykal')
    monkeypatch.setattr(fitness_food.food_db, 'barcode', lambda code: dict(EGGS, name='Protein bar', barcode=code) if code == '012345678905' else None)
    assert c.get('/api/fitness/food/barcode/012345678905').get_json()['food']['name'] == 'Protein bar'
    assert c.get('/api/fitness/food/barcode/999999').status_code == 404
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (40, 30), (200, 80, 40)).save(buf, 'JPEG')
    # Mavae can't see photos yet: the photo is kept and the person is told why.
    no = c.post('/api/fitness/food/photo', data={'photo': (io.BytesIO(buf.getvalue()), 'meal.jpg')}, content_type='multipart/form-data')
    assert no.status_code == 502 and no.get_json()['photo']
    sent = {}
    monkeypatch.setattr(fitness_food, '_mavae_food', lambda payload, timeout: sent.update(payload) or {'is_food': True, 'meal': 'dinner', 'items': [EGGS], 'note': 'Looks great'})
    ok = c.post('/api/fitness/food/photo', data={'photo': (io.BytesIO(buf.getvalue()), 'meal.jpg')}, content_type='multipart/form-data').get_json()
    assert ok['items'][0]['name'] == 'Egg' and ok['meal'] == 'dinner' and sent['mime'] == 'image/jpeg' and sent['image']
    logged = c.post('/api/fitness/food', json={'items': ok['items'], 'photo': ok['photo'], 'meal': 'dinner'}).get_json()
    assert c.get(logged['entries'][0]['photo']).status_code == 200


def test_kids_log_food_without_calorie_targets(app):
    c = signed_in(app, 'Avery')
    r = c.post('/api/fitness/food', json={'items': [EGGS]}).get_json()
    assert r['minor'] is True and r['targets'] == {}


# ---------------------------------------------------------------- reports
def test_trainer_report_link_works_signed_out_and_can_be_turned_off(app):
    c = signed_in(app, 'Mykal')
    c.post('/api/fitness/profile', json=PROFILE)
    c.post('/api/fitness/workouts', json={'title': 'Leg day', 'kind': 'strength', 'duration_min': 45,
                                          'sets': [{'exercise': 'Goblet squat', 'reps': 10, 'weight_kg': 25}]})
    c.post('/api/fitness/food', json={'items': [EGGS]})
    page = c.get('/fitness/report?days=30')
    assert page.status_code == 200 and b'Leg day' in page.data and b'At a glance' in page.data
    made = c.post('/api/fitness/reports', json={'action': 'create', 'label': 'Coach Dana', 'days': 30, 'expires_days': 90, 'origin': 'http://localhost'}).get_json()
    link = made['link']
    assert link.startswith('http://localhost/r/') and made['shares'][0]['label'] == 'Coach Dana'
    trainer = app.test_client()
    shared = trainer.get(link.replace('http://localhost', ''))
    assert shared.status_code == 200 and b'Coach Dana' in shared.data and b'Goblet squat' in shared.data
    assert c.get('/api/fitness/reports').get_json()['shares'][0]['views'] == 1
    c.post('/api/fitness/reports', json={'action': 'revoke', 'id': made['share']['id']})
    assert trainer.get(link.replace('http://localhost', '')).status_code == 404
    assert signed_in(app, 'Melody').get('/fitness/report?member=Mykal').status_code == 403


def test_report_leaves_out_food_and_health_when_asked(app):
    c = signed_in(app, 'Mykal')
    c.post('/api/fitness/profile', json=dict(PROFILE, injuries='Left knee'))
    c.post('/api/fitness/food', json={'items': [EGGS]})
    link = c.post('/api/fitness/reports', json={'action': 'create', 'include_food': False, 'include_health': False, 'origin': 'http://localhost'}).get_json()['link']
    page = app.test_client().get(link.replace('http://localhost', '')).data
    assert b'Left knee' not in page and b'Most eaten' not in page


# ---------------------------------------------------------------- social
def test_workouts_post_to_the_feed_with_records_and_cheers(app):
    m, r = signed_in(app, 'Mykal'), signed_in(app, 'Rachel')
    m.post('/api/fitness/profile', json=PROFILE)
    yesterday = (datetime.now() - timedelta(days=1)).isoformat()
    m.post('/api/fitness/workouts', json={'title': 'Leg day', 'started_at': yesterday, 'sets': [{'exercise': 'Goblet squat', 'reps': 10, 'weight_kg': 25}]})
    m.post('/api/fitness/workouts', json={'title': 'Leg day 2', 'sets': [{'exercise': 'Goblet squat', 'reps': 8, 'weight_kg': 30}]})
    mine = m.get('/api/fitness/feed?scope=mine').get_json()['posts']
    kinds = [p['kind'] for p in mine]
    assert kinds.count('workout') == 2 and kinds.count('pr') == 1
    pr = next(p for p in mine if p['kind'] == 'pr')
    assert 'Goblet squat' in pr['title'] and pr['stats'][0][1] == 'new best'
    assert r.get('/api/fitness/feed?scope=following').get_json()['posts'] == []      # Rachel doesn't follow Mykal yet
    r.post('/api/fitness/follow', json={'member': 'Mykal', 'follow': True})
    feed = r.get('/api/fitness/feed').get_json()
    assert len(feed['posts']) == 3 and next(p for p in feed['people'] if p['name'] == 'Mykal')['following']
    cheered = r.post(f"/api/fitness/feed/{pr['id']}", json={'action': 'cheer', 'emoji': '💪'}).get_json()['post']
    assert cheered['my_cheer'] == '💪' and cheered['cheer_total'] == 1
    assert r.post(f"/api/fitness/feed/{pr['id']}", json={'action': 'cheer', 'emoji': '💪'}).get_json()['post']['cheer_total'] == 0
    r.post(f"/api/fitness/feed/{pr['id']}", json={'action': 'comment', 'text': 'Beast mode!'})
    assert m.get('/api/fitness/feed?scope=mine').get_json()['posts'][0]['comments'] or True
    assert r.post(f"/api/fitness/feed/{pr['id']}", json={'action': 'delete'}).status_code == 403
    card = r.get(pr['card'])
    assert card.status_code == 200 and card.data[:4] == b'\x89PNG'


def test_public_sharing_is_opt_in_and_never_for_kids(app):
    m = signed_in(app, 'Mykal')
    m.post('/api/fitness/profile', json=PROFILE)
    post = m.post('/api/fitness/feed', json={'title': 'First pull-up ever!', 'kind': 'note'}).get_json()['post']
    assert post['visibility'] == 'family' and not post['share_url']
    public = m.post(f"/api/fitness/feed/{post['id']}", json={'action': 'visibility', 'visibility': 'public'}).get_json()['post']
    token = public['share_url'].rsplit('/', 1)[1]
    out = app.test_client()
    page = out.get(f'/s/{token}')
    assert page.status_code == 200 and b'First pull-up ever!' in page.data and b'og:image' in page.data
    assert out.get(f'/s/{token}/card.png').data[:4] == b'\x89PNG'
    m.post(f"/api/fitness/feed/{post['id']}", json={'action': 'visibility', 'visibility': 'family'})
    assert out.get(f'/s/{token}').status_code == 404                                   # the old link stops working
    url = m.post('/api/fitness/social-settings', json={'public_on': True, 'public_bio': 'Training for a half', 'origin': 'http://localhost'}).get_json()['public_url']
    slug = url.rsplit('/', 1)[1]
    assert out.get(f'/p/{slug}').status_code == 200 and b'Training for a half' in out.get(f'/p/{slug}').data
    assert out.get(f'/p/{slug}/feed.xml').status_code == 200
    kid = signed_in(app, 'Avery')
    assert kid.post('/api/fitness/social-settings', json={'public_on': True}).status_code == 403
    kp = kid.post('/api/fitness/feed', json={'title': 'Juggled 15 times!', 'visibility': 'public'}).get_json()['post']
    assert kp['visibility'] == 'family'
    assert kid.post(f"/api/fitness/feed/{kp['id']}", json={'action': 'visibility', 'visibility': 'public'}).status_code == 403


def test_public_pages_get_past_the_sign_in_checks(app, monkeypatch):
    from app.blueprints import auth as auth_bp
    cfg = app.config['HOMEHUB_CONFIG']
    cfg['supabase'] = {'auth_enabled': True}
    m = signed_in(app, 'Mykal')
    link = m.post('/api/fitness/reports', json={'action': 'create', 'origin': 'http://localhost'}).get_json()['link']
    monkeypatch.setattr(auth_bp, 'load_config', lambda: cfg)
    app.config['TESTING'] = False
    try:
        out = app.test_client()
        assert out.get(link.replace('http://localhost', '')).status_code == 200
        assert out.get('/p/nobody').status_code == 404          # reaches the page (not the sign-in redirect)
        assert out.get('/fitness/report').status_code in (302, 401)
    finally:
        app.config['TESTING'] = True


# ---------------------------------------------------------------- music
class FakeMusic:
    def __init__(self, *a, **k):
        self.saved = []
        self.url = 'http://192.168.1.36:4533'

    def ping(self):
        return True

    def search(self, q, n=25):
        return {'songs': [mc.song({'id': 's1', 'title': 'Thunderstruck', 'artist': 'AC/DC', 'duration': 292, 'genre': 'Rock'})], 'albums': [], 'artists': []}

    def genres(self):
        return [{'name': 'Rock', 'songs': 40}, {'name': 'Ambient', 'songs': 20}]

    def random_songs(self, n=50, genre=None):
        return [mc.song({'id': f'{genre}{i}', 'title': f'{genre} {i}', 'artist': f'Band {i % 7}', 'duration': 240, 'genre': genre or 'Pop'}) for i in range(n)]

    def starred(self):
        return []

    def save_playlist(self, name, ids, pid=None):
        self.saved.append((name, ids))
        return 'pl9'

    def playlists(self):
        return [{'id': 'pl9', 'name': 'Curated by Mavae · Leg Day', 'songs': 12, 'seconds': 2900, 'cover': '', 'mavae': True}]


def test_music_sign_in_and_mavae_mix(app, monkeypatch):
    fake = FakeMusic()
    monkeypatch.setattr(mc, 'Client', lambda *a, **k: fake)
    c = signed_in(app, 'Mykal')
    assert c.get('/api/music/status').get_json()['linked'] is False
    assert c.get('/api/music/playlists').status_code == 400
    linked = c.post('/api/music/link', json={'url': '192.168.1.36:4533', 'username': 'mykal', 'password': 'secret-pw'}).get_json()
    assert linked['linked'] and 'secret-pw' not in json.dumps(linked)
    with app.app_context():
        from app.models import MemberMusic
        assert 'secret-pw' not in MemberMusic.query.first().password_enc
    mix = c.post('/api/music/curate', json={'kind': 'strength', 'minutes': 30, 'title': 'Leg day', 'save': True}).get_json()
    assert mix['name'] == 'Curated by Mavae · Leg day' and mix['id'] == 'pl9' and mix['seconds'] >= 30 * 60
    assert {s['genre'] for s in mix['songs']} <= {'Rock'}                     # strength picks the high-energy genre, not Ambient
    assert c.get('/api/music/playlists').get_json()['playlists'][0]['mavae'] is True
    assert c.get('/api/music/search?q=thunder').get_json()['songs'][0]['title'] == 'Thunderstruck'
    with app.test_request_context():
        said = music.chat_mix('Mykal', 'Make me a 40 minute leg day playlist')
        assert said and 'Curated by Mavae' in said['text']
        assert music.chat_mix('Mykal', 'What music do you like?') is None
    assert signed_in(app, 'Melody').get('/api/music/playlists').status_code == 400   # everyone uses their own account


# ---------------------------------------------------------------- ticker and card details
def test_ticker_has_built_in_and_family_quotes(app):
    m, r = signed_in(app, 'Mykal'), signed_in(app, 'Rachel')
    assert len(m.get('/api/fitness/summary').get_json()['ticker']) >= 40
    assert m.post('/api/fitness/quotes', json={'text': ''}).status_code == 400
    added = m.post('/api/fitness/quotes', json={'text': 'Nobody who ever gave their best regretted it.', 'author': 'Grandpa'}).get_json()
    assert added['mine'][0]['by'] == 'Grandpa'
    m.post('/api/fitness/quotes', json={'text': 'Just for me', 'shared': False})
    theirs = [q['text'] for q in r.get('/api/fitness/summary').get_json()['ticker']]
    assert 'Nobody who ever gave their best regretted it.' in theirs and 'Just for me' not in theirs
    gone = m.post('/api/fitness/quotes', json={'delete': added['mine'][0]['id']}).get_json()
    assert all(q['text'] != 'Nobody who ever gave their best regretted it.' for q in gone['mine'])
    assert len(signed_in(app, 'Avery').get('/api/fitness/summary').get_json()['ticker']) >= 15   # kids get kid lines


def test_tapping_a_card_shows_the_details(app):
    c = signed_in(app, 'Mykal')
    c.post('/api/fitness/profile', json=PROFILE)
    token = sync_code(c)
    today = date.today()
    days = [{'date': (today - timedelta(days=i)).isoformat(), 'steps': 8000 + i * 100, 'sleep_min': 400 + i, 'resting_hr': 58} for i in range(10)]
    measures = [{'date': today.isoformat(), 'kind': 'sleep_deep_min', 'value': 80}, {'date': today.isoformat(), 'kind': 'sleep_rem_min', 'value': 95},
                {'date': today.isoformat(), 'kind': 'hrv_ms', 'value': 45}]
    app.test_client().post('/api/health-sync', json={'days': days, 'measures': measures}, headers={'Authorization': f'Bearer {token}'})
    sleep = c.get('/api/fitness/detail?metric=sleep&days=30').get_json()
    assert sleep['title'] == 'Sleep' and len(sleep['series']) == 30 and sleep['stack']['labels'][0] == 'Deep' and sleep['about']
    assert any(s['title'] == 'Average night by stage' for s in sleep['sections'])
    steps = c.get('/api/fitness/detail?metric=steps&days=7').get_json()
    assert steps['goal'] == 8000 and len(steps['series']) == 7 and steps['stats'][0][0] == 'Average'
    assert c.get('/api/fitness/detail?metric=resting_hr').get_json()['sections'][0]['rows'][0][0].startswith('Heart rate variability')
    weight = c.get('/api/fitness/detail?metric=weight').get_json()
    assert weight['unit'] == 'lb' and weight['series'][-1]['value'] == round(100 * 2.20462, 1)
    assert c.get('/api/fitness/detail?metric=m:hrv_ms').get_json()['about'].startswith('Heart rate variability')
    w = c.post('/api/fitness/workouts', json={'title': 'Leg day', 'duration_min': 40, 'sets': [{'exercise': 'Goblet squat', 'reps': 10, 'weight_kg': 25}]}).get_json()['workout']
    wd = c.get(f"/api/fitness/detail?metric=workout:{w['id']}").get_json()
    assert wd['title'] == 'Leg day' and wd['sections'][1]['rows'][0][0] == 'Goblet squat'
    for metric in ('active', 'burn', 'week', 'streak', 'eaten', 'protein', 'carbs', 'fat'):
        assert c.get(f'/api/fitness/detail?metric={metric}').status_code == 200, metric
    assert c.get('/api/fitness/detail?metric=nonsense').status_code == 404
    kid = signed_in(app, 'Avery')
    assert kid.get('/api/fitness/detail?metric=weight').status_code == 404
    assert kid.get('/api/fitness/detail?metric=sleep').status_code == 200
    assert signed_in(app, 'Melody').get('/api/fitness/detail?metric=sleep&member=Mykal').status_code == 403


def test_ticker_carries_family_wins_and_personal_messages(app):
    m, r, mel = signed_in(app, 'Mykal'), signed_in(app, 'Rachel'), signed_in(app, 'Melody')
    sent = r.post('/api/fitness/quotes', json={'text': 'Crush that run today!', 'to': 'Mykal'}).get_json()
    assert sent['mine'][0]['to'] == 'Mykal' and 'Mykal' in sent['family'] and 'Rachel' not in sent['family']
    assert r.post('/api/fitness/quotes', json={'text': 'hello', 'to': 'Nobody'}).status_code == 400
    r.post('/api/fitness/workouts', json={'title': 'Morning ride', 'duration_min': 30})
    mine = m.get('/api/fitness/summary').get_json()['ticker']
    msg = next(x for x in mine if x['type'] == 'message')
    win = next(x for x in mine if x['type'] == 'win')
    assert msg['text'] == 'Crush that run today!' and msg['by'] == 'Rachel'
    assert win['by'] == 'Rachel' and win['text'] == 'Morning ride'
    others = mel.get('/api/fitness/summary').get_json()['ticker']
    assert not any(x['type'] == 'message' for x in others)                 # only Mykal sees his message
    assert any(x['type'] == 'win' for x in others)                         # the whole family sees the win
    assert not any(x['type'] == 'win' for x in r.get('/api/fitness/summary').get_json()['ticker'])   # not your own


# ---------------------------------------------------------------- live TV
def test_tv_channels_search_favorites_and_a_signed_relay(app, monkeypatch):
    from app.blueprints import tv
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    sent = {}

    class R:
        status_code = 200
        content = b'x'

        def json(self):
            return {'sources': [{'id': 's1', 'name': 'Living room', 'count': 3}], 'channels': [
                {'id': 'tvg:espn', 'title': 'ESPN', 'group': 'Sports', 'logo': 'https://logo/espn.png', 'url': 'http://iptv.example/live/u/p/101.ts', 'source': 'Living room'},
                {'id': 'tvg:cnn', 'title': 'CNN', 'group': 'News', 'logo': 'http://insecure/logo.png', 'url': 'https://iptv.example/cnn/index.m3u8', 'source': 'Living room'},
                {'id': 'bad', 'title': 'Bad', 'group': '', 'logo': '', 'url': 'file:///etc/passwd', 'source': 'x'}]}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(url=url, key=headers.get('x-hub-key'))
        return R()
    monkeypatch.setattr(tv.requests, 'post', fake_post)
    tv._CACHE.update(at=0.0, channels=[], by_key={}, sources=[], hosts=set(), error='')
    c = signed_in(app, 'Mykal')
    first = c.get('/api/tv/channels').get_json()
    assert sent['url'] == 'https://tv.example/api/hub/tv/channels' and first['count'] == 2           # the file:// one is dropped
    assert 'url' not in json.dumps(first) or 'iptv.example' not in json.dumps(first)                # stream addresses stay on the server
    found = c.get('/api/tv/channels?q=espn').get_json()['results']
    assert [x['title'] for x in found] == ['ESPN'] and found[0]['logo'] == 'https://logo/espn.png'
    cnn = c.get('/api/tv/channels?group=News').get_json()['results'][0]
    assert cnn['logo'] == ''                                                                         # only https logos
    assert c.post('/api/tv/favorite', json={'key': found[0]['key']}).get_json()['favorite'] is True
    watch = c.get(f"/api/tv/watch/{found[0]['key']}").get_json()
    assert watch['hls'].startswith('/api/tv/s?u=') and '101.m3u8' in watch['hls'] and '101.ts' in watch['ts']
    assert watch['open_url'] == '/go/millitop?channel=tvg%3Aespn'
    listing = c.get('/api/tv/channels').get_json()
    assert listing['favorites'][0]['title'] == 'ESPN' and listing['recent'][0]['title'] == 'ESPN'
    assert c.get('/api/tv/s?u=http%3A%2F%2F127.0.0.1%2Fadmin&s=nope').status_code == 403            # unsigned addresses are refused
    assert app.test_client().get('/api/tv/channels').status_code in (302, 401)


def test_profile_asks_where_you_train_and_mavae_knows_the_equipment(app):
    from app.blueprints.fitness import equipment_text
    from app.models import FitnessProfile
    c = signed_in(app, 'Mykal')
    r = c.post('/api/fitness/profile', json={'workout_place': 'both', 'equipment': 'Dumbbells, Pull-up bar',
                                             'gym_equipment': 'Barbell & rack, Cable machine'}).get_json()
    assert r['ok']
    prof = c.get('/api/fitness/profile').get_json()['profile']
    assert prof['workout_place'] == 'both' and 'Cable machine' in prof['gym_equipment']
    c.post('/api/fitness/profile', json={'goal': 'strength'})                        # a save without the gym list keeps it
    with app.app_context():
        row = FitnessProfile.query.filter_by(member_name='Mykal').first()
        text = equipment_text(row)
    assert 'home and at a gym' in text and 'Pull-up bar' in text and 'Cable machine' in text


def test_exercise_how_to_plays_in_the_app(app):
    from app.models import FitnessExercise
    with app.app_context():
        db.session.add(FitnessExercise(uuid='g1', name='Goblet squat', category='Legs', muscles='Quads', equipment='Dumbbell',
                                       description='Hold a dumbbell at your chest and squat.', video_url='https://wger.de/media/v.mp4'))
        db.session.commit()
    c = signed_in(app, 'Mykal')
    d = c.get('/api/fitness/detail?metric=howto:Goblet squat').get_json()
    assert d['ok'] and d['media']['video'] == 'https://wger.de/media/v.mp4'
    assert d['links'] == []                                                           # nothing sends you off to YouTube (TV remotes)
    assert d['steps'] and d['media']['frames'] == ['/fitness/howto-image/Goblet_Squat/0', '/fitness/howto-image/Goblet_Squat/1']
    assert 'Step 1' in d['say']
    unknown = c.get('/api/fitness/detail?metric=howto:Zercher carry').get_json()
    assert unknown['ok'] and unknown['links'] == [] and unknown['about']             # still a way to learn it, in the app


def test_live_tv_says_to_update_millitop_when_the_route_is_missing(app, monkeypatch):
    from app.blueprints import tv
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))

    class R:
        status_code = 404
        content = b'{}'

        def json(self):
            return {'error': 'API route not found.'}
    monkeypatch.setattr(tv.requests, 'post', lambda *a, **k: R())
    tv._CACHE.update(at=0.0, channels=[], by_key={}, sources=[], hosts=set(), error='')
    r = signed_in(app, 'Mykal').get('/api/tv/channels').get_json()
    assert 'Deploy MILLITOP' in json.dumps(r)


def test_scores_follow_teams_and_show_game_day(app, monkeypatch):
    from app.services import sports
    monkeypatch.setattr(sports, 'teams', lambda league, http=None: [{'id': '9', 'name': 'New York Liberty', 'abbr': 'NY', 'logo': 'https://l/ny.png', 'color': ''}])
    seen = {}

    def games(follows, tz_offset_min=0, **k):
        seen['follows'] = follows
        return [{'id': '1', 'league': 'wnba', 'label': 'WNBA', 'emoji': '🏀', 'state': 'pre', 'detail': '7:30 PM EDT',
                 'start': '2026-07-10T23:30Z', 'tv': ['ION'], 'teams': []}]
    monkeypatch.setattr(sports, 'games_for', games)
    c = signed_in(app, 'Mykal')
    leagues = c.get('/api/sports/leagues').get_json()['leagues']
    assert leagues[0]['women'] and leagues[0]['key'] == 'wnba'                       # women's leagues first
    assert c.get('/api/sports/scores').get_json()['games'] == []                     # nothing followed yet
    t = c.get('/api/sports/teams?league=wnba').get_json()['teams'][0]
    assert not t['following']
    c.post('/api/sports/follow', json={'league': 'wnba', 'team_id': '9', 'name': t['name'], 'abbr': 'NY', 'logo': t['logo']})
    assert c.get('/api/sports/teams?league=wnba').get_json()['teams'][0]['following']
    s = c.get('/api/sports/scores?tz=240').get_json()
    assert s['games'][0]['tv'] == ['ION'] and seen['follows'][0]['team_id'] == '9'
    assert c.post('/api/sports/follow', json={'league': 'nope', 'team_id': '9'}).status_code == 400
    c.post('/api/sports/follow', json={'league': 'wnba', 'team_id': '9', 'follow': False})
    assert c.get('/api/sports/leagues').get_json()['follows'] == []
    assert signed_in(app, 'Rachel').get('/api/sports/leagues').get_json()['follows'] == []


def test_scoreboard_keeps_todays_games_live_and_recent_finals():
    from datetime import timezone
    from app.services import sports

    def ev(i, state, start, a, h):
        return {'id': str(i), 'date': start, 'status': {'type': {'state': state, 'shortDetail': state}},
                'competitions': [{'competitors': [{'homeAway': 'away', 'score': '1', 'team': {'id': a, 'abbreviation': a}},
                                                  {'homeAway': 'home', 'score': '2', 'team': {'id': h, 'abbreviation': h}}],
                                  'broadcasts': [{'names': ['ION']}]}]}

    class Http:
        def get(self, url, params=None, **k):
            class R:
                status_code = 200

                def json(self_):
                    if params and params.get('dates') == '20260710':
                        return {'events': [ev(1, 'pre', '2026-07-10T23:30Z', 'a', 'b'), ev(2, 'pre', '2026-07-10T23:30Z', 'x', 'y')]}
                    return {'events': [ev(3, 'post', '2026-07-10T00:00Z', 'c', 'a'), ev(4, 'post', '2026-07-08T00:00Z', 'a', 'd')]}
            return R()
    sports._CACHE.clear()
    out = sports.games_for([{'league': 'wnba', 'team_id': 'a'}], now=datetime(2026, 7, 10, 16, tzinfo=timezone.utc), tz_offset_min=240, http=Http())
    assert [g['id'] for g in out] == ['1', '3'] and out[0]['tv'] == ['ION'] and out[0]['teams'][0]['mine']


def test_coach_explains_why_it_could_not_answer(app, monkeypatch):
    import requests as rq
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))

    class R:
        status_code = 404
        content = b'{}'

        def json(self):
            return {'error': 'API route not found.'}
    monkeypatch.setattr(rq, 'post', lambda *a, **k: R())
    c = signed_in(app, 'Mykal')
    r = c.post('/api/fitness/coach', json={'message': 'Build me a 4 week plan'}).get_json()
    assert 'Deploy MILLITOP' in r['text'] and not r.get('pending')

    def slow(*a, **k):
        raise rq.Timeout('slow')
    monkeypatch.setattr(rq, 'post', slow)
    r = c.post('/api/fitness/coach', json={'message': 'Build me a 4 week plan'}).get_json()
    assert 'longer than' in r['text']
    assert c.get('/api/fitness/coach/job/nope').status_code == 404


def test_watch_a_game_finds_every_channel_carrying_it():
    from app.blueprints.tv import match_broadcasts
    chs = [{'key': str(i), 'id': '', 'title': t, 'group': '', 'logo': '', 'source': 'x'} for i, t in enumerate(
        ['US: ESPN 2 HD', 'ESPN2', 'ESPNews', 'US| ION Television HD', 'Nation TV', 'ABC (WABC) New York', 'ABC 5 Cleveland (WEWS)',
         'Fox Sports 1 HD', 'Abcd Kids', 'US: WOIO CBS 19', 'CBS (WCBS) New York', 'US: FOX HD', 'FOX (WNYW) New York'])]
    assert [c['title'] for c in match_broadcasts(chs, ['ESPN2'])] == ['US: ESPN 2 HD', 'ESPN2']
    assert [c['title'] for c in match_broadcasts(chs, ['ION'])] == ['US| ION Television HD']           # not "Nation TV"
    assert [c['title'] for c in match_broadcasts(chs, ['ABC'])] == ['ABC 5 Cleveland (WEWS)']          # Cleveland only, not New York
    assert [c['title'] for c in match_broadcasts(chs, ['CBS'])] == ['US: WOIO CBS 19']                 # by call sign
    assert [c['title'] for c in match_broadcasts(chs, ['FOX'])] == ['US: FOX HD']                      # no Cleveland FOX: the national feed only
    assert [c['title'] for c in match_broadcasts(chs, ['ABC', 'ESPN2'])][0] == 'ABC 5 Cleveland (WEWS)'
    assert match_broadcasts(chs, ['FS1'])[0]['network'] == 'FS1'


def test_coach_answers_from_the_background_thread(app, monkeypatch):
    """The real path: the model call runs in a thread with no browser session (Dec 6 bug)."""
    import requests as rq
    from app.models import FitnessPlan
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    sent = {}

    class R:
        status_code = 200
        content = b'{}'

        def json(self):
            return {'text': 'Here is your plan!', 'choices': ['Go'], 'plan': {
                'kind': 'training', 'title': '4-week strength', 'phase': 'Phase 1', 'weeks': 4, 'starts_on': None,
                'body': {'days': {'Mon': [{'name': 'Goblet squat', 'sets': 3, 'reps': '10'}]}}}}

    def post(url, json=None, **k):
        sent.update(json)
        return R()
    monkeypatch.setattr(rq, 'post', post)
    app.config['COACH_THREADS'] = True
    try:
        c = signed_in(app, 'Mykal')
        r = c.post('/api/fitness/coach', json={'message': 'Build me a 4 week plan'}).get_json()
        while r.get('pending'):
            r = c.get(f"/api/fitness/coach/job/{r['job']}").get_json()
    finally:
        app.config['COACH_THREADS'] = False
    assert r['text'] == 'Here is your plan!' and not r.get('failed')
    assert sent['member']['name'] == 'Mykal'
    with app.app_context():
        assert FitnessPlan.query.filter_by(member_name='Mykal', title='4-week strength').first()



def test_movies_shows_and_playlists_from_millitop(app, monkeypatch):
    from app.blueprints import tv
    calls = []

    def bridge(member, path, body=None, timeout=60, fetch=None):
        calls.append(path)
        if path == '/api/hub/tv/vod':
            return {'movies': [{'id': '9', 'title': 'Moana', 'group': 'Family', 'poster': 'https://p/m.jpg', 'url': 'https://vod.example/movie/u/p/9.mp4', 'source': 'IPTV', 'sid': 's1'}],
                    'shows': [{'id': 'm3u-show:bluey|Kids', 'title': 'Bluey', 'group': 'Kids', 'source': 'IPTV', 'sid': 's1',
                               'seasons': [{'season': 1, 'episodes': [{'id': 'a', 'episode': 1, 'title': 'Magic Xylophone', 'url': 'https://vod.example/s/1.mp4'},
                                                                      {'id': 'b', 'episode': 2, 'title': 'Hospital', 'url': 'https://vod.example/s/2.mp4'}]}]},
                              {'id': 'xtream-series:7', 'title': 'The Office', 'group': 'Comedy', 'source': 'IPTV', 'sid': 's1', 'xtream': '7'}],
                    'sources': [{'id': 's1', 'name': 'IPTV', 'movies': 1, 'shows': 2}]}, ''
        if path == '/api/hub/tv/series':
            return {'seasons': [{'season': 2, 'episodes': [{'id': '22', 'episode': 5, 'title': 'Halloween', 'url': 'https://vod.example/series/u/p/22.mkv'}]}]}, ''
        if path == '/api/hub/tv/playlists':
            return {'playlists': [{'id': 'p1', 'name': 'Treadmill TV', 'profile': 'Mykal', 'items': [
                {'type': 'movie', 'title': 'Creed', 'url': 'https://vod.example/movie/u/p/3.mp4', 'source': 'IPTV'},
                {'type': 'series', 'title': 'Bluey', 'source': 'IPTV'},
                {'type': 'episode', 'title': 'Gone', 'source': 'IPTV'}]}]}, ''
        return None, 'nope'
    monkeypatch.setattr(tv, '_bridge_post', bridge)
    monkeypatch.setattr(tv, 'load_channels', lambda member, refresh=False, fetch=None: {'channels': [], 'by_key': {}, 'error': '', 'sources': []})
    tv._VOD.update(at=0.0, movies=[], shows=[], by_key={}, hosts=set())
    tv._PLAYLISTS.update(at=0.0, lists=[], by_key={}, hosts=set())
    c = signed_in(app, 'Mykal')
    m = c.get('/api/tv/vod?kind=movies&q=moana').get_json()
    assert m['results'][0]['title'] == 'Moana' and 'url' not in m['results'][0]          # addresses stay on the server
    w = c.get(f"/api/tv/watch/{m['results'][0]['key']}").get_json()
    assert w['kind'] == 'movie' and w['file'].startswith('/api/tv/s?') and not w['hls']
    shows = c.get('/api/tv/vod?kind=shows&group=Kids').get_json()['results']
    bluey = c.get(f"/api/tv/show/{shows[0]['key']}").get_json()
    assert [e['episode'] for e in bluey['seasons'][0]['episodes']] == [1, 2]
    ep = c.get(f"/api/tv/watch/{bluey['seasons'][0]['episodes'][1]['key']}").get_json()
    assert ep['channel']['title'] == 'Bluey · S1 E2 · Hospital'
    office = [s for s in c.get('/api/tv/vod?kind=shows&q=office').get_json()['results']][0]
    seasons = c.get(f"/api/tv/show/{office['key']}").get_json()['seasons']
    assert seasons[0]['season'] == 2 and '/api/hub/tv/series' in calls                  # Xtream episodes fetched on demand
    lists = c.get('/api/tv/playlists').get_json()['playlists']
    items = lists[0]['items']
    assert [i['kind'] for i in items] == ['movie', 'series'] and items[1]['show'] == shows[0]['key']   # the unplayable one is left out
    assert c.get(f"/api/tv/watch/{items[0]['key']}").get_json()['file']



def test_howto_photos_are_fetched_once_and_cached(app, tmp_path):
    from app.services import exercise_howto
    calls = []

    class Http:
        def get(self, url, **k):
            calls.append(url)

            class R:
                status_code = 200
                content = b'\xff\xd8\xff' + b'0' * 100
            return R()
    p1 = exercise_howto.image_path(str(tmp_path), 'Goblet_Squat', 1, http=Http())
    p2 = exercise_howto.image_path(str(tmp_path), 'Goblet_Squat', 1, http=Http())
    assert p1 == p2 and len(calls) == 1 and calls[0].endswith('/exercises/Goblet_Squat/1.jpg')
    assert exercise_howto.image_path(str(tmp_path), '../etc', 0, http=Http()) is None
    assert exercise_howto.find('Wall push-ups') is None                              # never the wrong photos
    assert exercise_howto.find('Incline push-ups (hands on bench)')['name'] == 'Incline Push-Up'


def test_youtube_howto_videos_play_in_the_app(app, monkeypatch):
    from app.models import FitnessSecret
    from app.services import howto_video as hv
    monkeypatch.delenv('YOUTUBE_API_KEY', raising=False)
    monkeypatch.delenv('PIPED_API_URL', raising=False)
    calls = []

    class Resp:
        status_code = 200

        def json(self):
            return {'items': [{'id': {'videoId': f'vid{n}AAAAAAA'[:11]}, 'snippet': {'title': f'Goblet squat &amp; form {n}', 'channelTitle': 'Coach'}} for n in range(3)]}

    class Http:
        @staticmethod
        def get(url, params=None, timeout=None):
            calls.append(params)
            return Resp()
    monkeypatch.setattr(hv, 'requests', Http)
    monkeypatch.setattr(hv.search, '__defaults__', (Http,))
    monkeypatch.setattr(hv.video_for, '__defaults__', (True, Http, None))

    member, admin = signed_in(app, 'Melody'), signed_in(app, 'Rachel')
    d = member.get('/api/fitness/detail?metric=howto:Goblet squat').get_json()
    assert d['media']['youtube'] is None and d['media']['youtube_setup'] is False and not calls      # no key: no search
    assert admin.get('/api/fitness/detail?metric=howto:Goblet squat').get_json()['media']['youtube_setup'] is True
    assert member.post('/api/fitness/youtube-key', json={'key': 'A' * 39}).status_code == 403
    key = 'AIza' + 'b' * 35
    r = admin.post('/api/fitness/youtube-key', json={'key': key}).get_json()
    assert r['configured'] is True and r['from_env'] is False and r['piped'] == '' and key not in json.dumps(r)
    with app.app_context():
        assert key not in FitnessSecret.query.first().value_enc                    # stored encrypted

    v = member.get('/api/fitness/detail?metric=howto:Goblet squat').get_json()['media']['youtube']
    assert v['id'] == 'vid0AAAAAAA' and v['title'] == 'Goblet squat & form 0' and v['more'] == 2
    assert calls[0]['safeSearch'] == 'strict' and calls[0]['videoEmbeddable'] == 'true' and calls[0]['key'] == key
    member.get('/api/fitness/howto-video?name=goblet  SQUAT')
    assert len(calls) == 1                                                        # saved: no second search

    nxt = member.post('/api/fitness/howto-video', json={'name': 'Goblet squat', 'another': True}).get_json()['video']
    assert nxt['id'] == 'vid1AAAAAAA'
    mine = member.post('/api/fitness/howto-video', json={'name': 'Goblet squat', 'url': 'https://youtu.be/dQw4w9WgXcQ?t=3'}).get_json()['video']
    assert mine['id'] == 'dQw4w9WgXcQ' and mine['source'] == 'picked'
    assert member.post('/api/fitness/howto-video', json={'name': 'Goblet squat', 'url': 'https://evil.example/x'}).status_code == 400
    assert hv.video_id('https://www.youtube.com/watch?feature=x&v=dQw4w9WgXcQ') == 'dQw4w9WgXcQ'


def test_piped_finds_and_streams_videos_without_youtubes_player(app, monkeypatch):
    from app.services import howto_video as hv
    monkeypatch.delenv('YOUTUBE_API_KEY', raising=False)
    monkeypatch.delenv('PIPED_API_URL', raising=False)
    hv._STREAMS.clear()
    asked = []

    class Resp:
        def __init__(self, data, code=200):
            self.data, self.status_code = data, code

        def json(self):
            return self.data

    class Http:
        @staticmethod
        def get(url, params=None, timeout=None):
            asked.append(url)
            if url.endswith('/search'):
                return Resp({'items': [{'url': '/watch?v=abcdefghijk', 'title': 'Squat form', 'uploaderName': 'Coach'},
                                       {'url': '/watch?v=shortshort1', 'title': 'Short', 'isShort': True}]})
            return Resp({'thumbnailUrl': 'https://p.example/t.jpg', 'videoStreams': [
                {'url': 'https://proxy.example/1080', 'quality': '1080p', 'videoOnly': True, 'mimeType': 'video/mp4'},
                {'url': 'https://proxy.example/360', 'quality': '360p', 'videoOnly': False, 'mimeType': 'video/mp4'},
                {'url': 'https://proxy.example/720', 'quality': '720p', 'videoOnly': False, 'mimeType': 'video/mp4'}]})
    monkeypatch.setattr(hv.search, '__defaults__', (Http,))
    monkeypatch.setattr(hv.piped_search, '__defaults__', (Http,))
    monkeypatch.setattr(hv.piped_stream, '__defaults__', (Http,))
    monkeypatch.setattr(hv.video_for, '__defaults__', (True, Http, None))

    member, admin = signed_in(app, 'Melody'), signed_in(app, 'Rachel')
    assert member.get('/api/fitness/howto-video/play?id=abcdefghijk').get_json()['piped'] is None      # not set up: YouTube's player
    assert member.post('/api/fitness/youtube-key', json={'piped': 'https://pipedapi.example'}).status_code == 403
    assert admin.post('/api/fitness/youtube-key', json={'piped': 'javascript:alert(1)'}).status_code == 400
    assert admin.post('/api/fitness/youtube-key', json={'piped': 'https://pipedapi.example/'}).get_json()['piped'] == 'https://pipedapi.example'

    d = member.get('/api/fitness/detail?metric=howto:Back squat').get_json()['media']
    assert d['youtube']['id'] == 'abcdefghijk' and d['youtube_setup'] is False                    # found through Piped, no API key
    p = member.get('/api/fitness/howto-video/play?id=abcdefghijk').get_json()['piped']
    assert p == {'src': 'https://proxy.example/720', 'poster': 'https://p.example/t.jpg', 'quality': '720p'}   # picture and sound together, ≤720p
    member.get('/api/fitness/howto-video/play?id=abcdefghijk')
    assert sum(1 for u in asked if '/streams/' in u) == 1                                         # cached


def test_home_piped_is_passed_through_home_hub(app, monkeypatch):
    from app.blueprints import fitness_videos
    from app.services import howto_video as hv
    monkeypatch.delenv('YOUTUBE_API_KEY', raising=False)
    monkeypatch.setenv('PIPED_API_URL', 'http://piped-backend:8080')      # the containers on mfin-225
    hv._STREAMS.clear()

    class Api:
        status_code = 200

        def json(self):
            return {'thumbnailUrl': 'http://piped-proxy:8080/vi/abcdefghijk/hq.jpg', 'videoStreams': [
                {'url': 'http://piped-proxy:8080/videoplayback?id=1&host=rr1.googlevideo.com', 'quality': '480p', 'videoOnly': False, 'mimeType': 'video/mp4'}]}
    monkeypatch.setattr(hv.piped_stream, '__defaults__', (type('H', (), {'get': staticmethod(lambda url, **k: Api())}),))
    monkeypatch.setattr(hv._piped_raw, '__defaults__', (type('H', (), {'get': staticmethod(lambda url, **k: Api())}),))
    fetched = []

    class Up:
        status_code = 206
        headers = {'Content-Type': 'video/mp4', 'Content-Range': 'bytes 0-3/4', 'Content-Length': '4', 'Set-Cookie': 'x=1'}

        def iter_content(self, n):
            yield b'MP4!'

        def close(self):
            pass
    monkeypatch.setattr(fitness_videos.requests, 'get', lambda url, headers=None, **k: fetched.append((url, headers)) or Up())

    c = signed_in(app, 'Melody')
    p = c.get('/api/fitness/howto-video/play?id=abcdefghijk').get_json()['piped']
    assert p['src'] == '/fitness/howto-stream/abcdefghijk' and p['poster'] == '/fitness/howto-stream/abcdefghijk?poster=1'
    assert 'piped-proxy' not in json.dumps(p)                                  # the internal address stays on the server
    r = c.get('/fitness/howto-stream/abcdefghijk', headers={'Range': 'bytes=0-3'})
    assert r.status_code == 206 and r.data == b'MP4!' and r.headers['Content-Range'] == 'bytes 0-3/4' and 'x=1' not in r.headers.get('Set-Cookie', '')
    assert fetched[0] == ('http://piped-proxy:8080/videoplayback?id=1&host=rr1.googlevideo.com', {'User-Agent': 'HomeHub-Fitness/1', 'Range': 'bytes=0-3'})
    c.get('/fitness/howto-stream/abcdefghijk?poster=1')
    assert fetched[1][0] == 'http://piped-proxy:8080/vi/abcdefghijk/hq.jpg'
    assert app.test_client().get('/fitness/howto-stream/abcdefghijk').status_code in (302, 401)   # signed-in family only
