"""Mavae Home devices: registration, one sign-in with per-person settings, messages, memos, routines."""
import io

import pytest

from app import create_app, db
from app.models import FamilyMember, MavaeMessage, Note


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite://',
        'SECRET_KEY': 'test',
        'UPLOAD_FOLDER': str(tmp_path),
        'HOMEHUB_CONFIG': {
            'admin_name': 'Rachel',
            'family_members': ['Rachel', 'Mykal', 'Avery', 'Harley', 'Grandma'],
        },
    })
    with app.app_context():
        db.create_all()
        for name, role, tier, pin in [('Rachel', 'admin', 'immediate', '1234'), ('Mykal', 'admin', 'immediate', ''),
                                      ('Avery', 'child', 'immediate', ''), ('Harley', 'child', 'immediate', ''),
                                      ('Grandma', 'member', 'extended', '')]:
            if not FamilyMember.query.filter_by(name=name).first():
                db.session.add(FamilyMember(name=name, role=role, access_tier=tier, pin=pin or None))
        db.session.commit()
    return app


def as_member(client, name):
    with client.session_transaction() as session:
        session['current_member'] = name


def register(client, name=None):
    """Registers a new screen. (The device cookie is dropped afterwards, so each call is a
    different screen even from one test client.)"""
    body = client.post('/api/mavae/devices/register', json={'name': name} if name else {}).get_json()
    assert body['ok'], body
    client.delete_cookie('mavae_device')
    return body


def test_register_is_stable_and_records_who_is_signed_in(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    first = register(c, 'Kitchen')
    key = first['device']['key']
    again = c.post('/api/mavae/devices/register', json={'key': key}).get_json()
    assert again['device']['key'] == key and again['device']['name'] == 'Kitchen'
    assert again['me']['name'] == 'Mykal'
    listed = c.get('/api/mavae/devices').get_json()['devices']
    assert len(listed) == 1 and listed[0]['signed_in'] == 'Mykal' and listed[0]['online']


def test_personal_settings_follow_the_person_to_another_device(app):
    kitchen, kids = app.test_client(), app.test_client()
    as_member(kitchen, 'Rachel')
    as_member(kids, 'Mykal')
    register(kitchen, 'Kitchen')
    kids_key = register(kids, "Kids' room")['device']['key']

    saved = kitchen.put('/api/mavae/me', json={'prefs': {'start_page': 'sounds', 'sound': 'brown', 'volume': 20, 'clock_24h': True, 'bogus': 1}}).get_json()
    assert saved['me']['prefs']['start_page'] == 'sounds' and saved['me']['prefs']['volume'] == 20
    assert 'bogus' not in saved['me']['prefs']

    # Mykal's own settings are untouched
    assert kids.get(f'/api/mavae/devices/{kids_key}/poll').get_json()['me']['prefs']['start_page'] == 'home'
    # Rachel signs in on the kids' room device: her settings come with her
    as_member(kids, 'Rachel')
    me = kids.get(f'/api/mavae/devices/{kids_key}/poll').get_json()['me']
    assert me['name'] == 'Rachel' and me['prefs']['sound'] == 'brown' and me['prefs']['clock_24h'] is True


def test_switching_person_on_a_device_uses_the_hub_pin(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    key = register(c, 'Kitchen')['device']['key']
    assert c.post('/api/member-login', json={'name': 'Rachel', 'pin': ''}).status_code == 403
    assert c.post('/api/member-login', json={'name': 'Rachel', 'pin': '1234'}).status_code == 200
    assert c.get(f'/api/mavae/devices/{key}/poll').get_json()['device']['signed_in'] == 'Rachel'


def test_send_text_and_voice_to_chosen_device_only(app):
    kitchen, kids = app.test_client(), app.test_client()
    as_member(kitchen, 'Rachel')
    as_member(kids, 'Mykal')
    kitchen_key = register(kitchen, 'Kitchen')['device']['key']
    kids_key = register(kids, "Kids' room")['device']['key']

    r = kitchen.post('/api/mavae/messages', data={'to': kids_key, 'text': 'Lights out!', 'from': 'Rachel', 'from_device': kitchen_key})
    assert r.status_code == 200 and r.get_json()['sent_to'] == ["Kids' room"]
    voice = {'to': kids_key, 'audio': (io.BytesIO(b'\x1aE\xdf\xa3' + b'0' * 2000), 'voice.webm', 'audio/webm')}
    assert kitchen.post('/api/mavae/messages', data=voice, content_type='multipart/form-data').status_code == 200

    inbox = kids.get(f'/api/mavae/devices/{kids_key}/poll').get_json()
    assert inbox['unread'] == 2
    audio_url = next(m['audio_url'] for m in inbox['messages'] if m['audio_url'])
    assert kids.get(audio_url).status_code == 200
    assert kitchen.get(f'/api/mavae/devices/{kitchen_key}/poll').get_json()['unread'] == 0

    msg_id = inbox['messages'][0]['id']
    kids.post(f'/api/mavae/messages/{msg_id}/read')
    assert kids.get(f'/api/mavae/devices/{kids_key}/poll').get_json()['unread'] == 1


def test_send_to_all_skips_the_sending_device_and_rejects_bad_input(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    a = register(c, 'Kitchen')['device']['key']
    register(c, 'Office')
    register(c, "Kids' room")
    sent = c.post('/api/mavae/messages', data={'to': 'all', 'text': 'Dinner!', 'from_device': a}).get_json()
    assert sorted(sent['sent_to']) == ["Kids' room", 'Office']
    assert c.post('/api/mavae/messages', data={'to': 'all', 'text': ''}).status_code == 400
    assert c.post('/api/mavae/messages', data={'to': 'nope', 'text': 'hi'}).status_code == 400
    bad = {'to': a, 'audio': (io.BytesIO(b'0' * 2000), 'x.exe', 'application/octet-stream')}
    assert c.post('/api/mavae/messages', data=bad, content_type='multipart/form-data').status_code == 400


def test_memo_to_a_device_also_goes_on_the_memo_board(app):
    c = app.test_client()
    as_member(c, 'Rachel')
    key = register(c, 'Kitchen')['device']['key']
    r = c.post('/api/mavae/messages', data={'to': key, 'kind': 'memo', 'text': 'Field trip forms due Friday', 'from': 'Rachel'})
    assert r.status_code == 200
    with app.app_context():
        note = Note.query.filter_by(note_type='memo').one()
        msg = MavaeMessage.query.one()
        assert msg.kind == 'memo' and msg.memo_id == note.id and note.creator == 'Rachel'

    # and a memo written on the Home Screen can be popped up on chosen devices
    r = c.post('/api/home-screen/memos', json={'text': 'Pizza night', 'devices': [key]})
    assert r.get_json()['sent_to'] == ['Kitchen']
    kinds = [m['kind'] for m in c.get(f'/api/mavae/devices/{key}/poll').get_json()['messages']]
    assert kinds == ['memo', 'memo']


def test_extended_family_cannot_register_or_send(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    key = register(c, 'Kitchen')['device']['key']
    as_member(c, 'Grandma')
    assert c.post('/api/mavae/devices/register', json={}).status_code == 403
    assert c.post('/api/mavae/messages', data={'to': key, 'text': 'hi'}).status_code == 403


def test_routines_check_off_per_child(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    body = c.get('/api/mavae/routines?routine=morning&day=2026-12-01').get_json()
    assert body['children'] == ['Avery', 'Harley'] and len(body['items']) >= 5
    item = body['items'][0]['id']
    assert c.post('/api/mavae/routines/check', json={'item_id': item, 'child': 'Avery', 'day': '2026-12-01', 'done': True}).status_code == 200
    done = c.get('/api/mavae/routines?routine=morning&day=2026-12-01').get_json()['done']
    assert done['Avery'] == [item] and done['Harley'] == []
    c.post('/api/mavae/routines/check', json={'item_id': item, 'child': 'Avery', 'day': '2026-12-01', 'done': False})
    assert c.get('/api/mavae/routines?routine=morning&day=2026-12-01').get_json()['done']['Avery'] == []
    assert c.post('/api/mavae/routines/check', json={'item_id': item, 'child': 'Nobody', 'day': '2026-12-01'}).status_code == 404


def test_mavae_pages_render(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    assert c.get('/mavae').status_code == 200
    assert c.get('/mavae/send').status_code == 200


def test_morning_channel_is_a_personal_setting(app):
    c = app.test_client()
    as_member(c, 'Rachel')
    me = c.put('/api/mavae/me', json={'prefs': {'morning_channel': 'Good Morning America'}}).get_json()['me']
    assert me['prefs']['morning_channel'] == 'Good Morning America'
    as_member(c, 'Mykal')
    assert c.get('/api/mavae/me').get_json()['me']['prefs']['morning_channel'] == ''


def test_weather_uses_a_household_location_and_news_survives_a_dead_feed(app, monkeypatch):
    from app.blueprints import mavae_home
    from app.services.weather_service import DailyForecast, WeatherData, WeatherService
    mavae_home._CACHE.clear()
    c = app.test_client()
    as_member(c, 'Mykal')
    assert c.get('/api/mavae/weather').status_code == 404  # nobody has set a location yet
    with app.app_context():
        row = FamilyMember.query.filter_by(name='Rachel').first()
        row.weather_latitude, row.weather_longitude, row.weather_location_name = 35.78, -78.64, 'Raleigh'
        db.session.commit()
    fake = WeatherData('Raleigh', 35.78, -78.64, 41.2, 2, 'Partly cloudy', 5.5, 60, 37.0, '', '',
                       [DailyForecast('2026-12-01', 51, 34, 2, 'Partly cloudy', 10)])
    monkeypatch.setattr(WeatherService, 'fetch_weather', classmethod(lambda cls, *a, **k: fake))
    w = c.get('/api/mavae/weather').get_json()['weather']
    assert w['temp'] == 41 and w['location'] == 'Raleigh' and w['days'][0]['high'] == 51

    def boom(url, name='', desk='news'):
        raise OSError('feed down')
    monkeypatch.setattr(mavae_home, '_read_feed', boom)
    r = c.get('/api/mavae/news').get_json()
    assert r['headlines'] == [] and [d['key'] for d in r['desks']] == ['news', 'pop', 'tech', 'kitchen']
    assert all(d['items'] == [] for d in r['desks'])


def test_headline_desks_mix_outlets_skip_blocked_ones_and_open_in_the_reader(app, monkeypatch):
    from app.blueprints import mavae_home
    from app.services import news
    mavae_home._CACHE.clear()
    asked = []

    def feed(url, name='', desk='news'):
        asked.append(url)
        return [{'id': news.item_id(f'{url}#{n}'), 'desk': desk, 'title': f'{name} story {n}', 'link': f'https://{desk}.example/{len(asked)}-{n}',
                 'source': name, 'published': f'2026-12-07T0{n}:00:00+00:00', 'summary': 'Short summary', 'image': '', 'author': ''} for n in range(5)]
    monkeypatch.setattr(mavae_home, '_read_feed', feed)
    with app.app_context():
        app.config['HOMEHUB_CONFIG'] = dict(app.config.get('HOMEHUB_CONFIG') or {}, news_desks={'news': ['https://www.foxnews.com/rss', 'https://extra.example/rss']})
    c = app.test_client()
    as_member(c, 'Mykal')
    r = c.get('/api/mavae/news').get_json()
    assert not any('foxnews' in u for u in asked) and 'https://extra.example/rss' in asked     # blocked outlets never fetched
    top = r['desks'][0]['items']
    assert len({i['source'] for i in top[:6]}) >= 5                                           # outlets take turns
    assert {d['label'] for d in r['desks']} == {'Top news', 'Pop culture', 'Tech', 'Kitchen & home'}

    story = r['desks'][3]['items'][0]
    monkeypatch.setattr(news, 'read_article', lambda url, http=None: {'blocks': [{'type': 'p', 'text': 'Whisk the eggs.'}], 'image': '', 'author': 'Deb'})
    page = c.get(f"/api/mavae/news/read?id={story['id']}").get_json()
    assert page['item']['title'] == story['title'] and page['blocks'][0]['text'] == 'Whisk the eggs.' and page['author'] == 'Deb'
    assert c.get('/api/mavae/news/read?id=0123456789abcdef').status_code == 404                 # only stories from the desks
    assert news.blocked('https://video.foxnews.com/v/1') and news.blocked('https://nypost.com/x') and not news.blocked('https://www.npr.org/x')


def test_app_launcher_default_order_for_everyone():
    from pathlib import Path
    base = Path('templates/base.html').read_text(encoding='utf-8')
    order = ['/settings', '/home-screen', '/mavae', '/go/millitop', '/shopping', '/calendar', '/chores',
             '/gold-stars', '/cameras', '/mavae/send', '/daily-agenda', '/meal-planner']
    assert "const DEFAULT_ORDER = [" + ", ".join(f"'{p}'" for p in order[:7]) in base
    for href in order:  # every app in the list really is in the sidebar
        assert f'href="{href}"' in base


def test_camera_layout_is_chosen_per_device(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    key = register(c, 'Kids room')['device']['key']
    d = c.put(f'/api/mavae/devices/{key}', json={'settings': {'scene_cameras': ['kids', 'front'], 'big_camera': 'front'}}).get_json()['device']
    assert d['settings']['scene_cameras'] == ['kids', 'front'] and d['settings']['big_camera'] == 'front'
    d = c.put(f'/api/mavae/devices/{key}', json={'settings': {'big_camera': ''}}).get_json()['device']
    assert d['settings']['big_camera'] == '' and d['settings']['scene_cameras'] == ['kids', 'front']


def test_usual_morning_channel_comes_from_millitop_and_opens_live_tv(app, monkeypatch):
    import requests
    from app.blueprints import mavae as assistant
    c = app.test_client()
    as_member(c, 'Rachel')
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    seen = {}

    class Reply:
        status_code = 200
        content = b'x'

        def json(self):
            return {'channel': {'id': 'tvg:gma.us', 'title': 'Good Morning America', 'mornings': 9, 'minutes': 300}, 'matched': 'person'}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, window=json['window'], member=json['member']['name'])
        return Reply()
    monkeypatch.setattr(requests, 'post', fake_post)
    body = c.get('/api/mavae/tv/usual?tz=America/New_York&from=5&to=11').get_json()
    assert seen['url'] == 'https://tv.example/api/hub/tv/usual' and seen['member'] == 'Rachel'
    assert seen['window']['tz'] == 'America/New_York' and seen['window']['from_hour'] == 5
    assert body['channel']['title'] == 'Good Morning America'
    assert body['open_url'] == '/go/millitop?channel=tvg%3Agma.us'

    # nothing learned yet: still offers MILLITOP TV (it opens on the last channel)
    Reply.json = lambda self: {'channel': None, 'matched': None}
    body = c.get('/api/mavae/tv/usual').get_json()
    assert body['channel'] is None and body['open_url'] == '/go/millitop?open=livetv'


def test_go_millitop_carries_the_channel(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    r = c.get('/go/millitop?channel=tvg:gma.us')
    assert r.status_code == 302 and 'open=livetv' in r.location and 'channel=tvg%3Agma.us' in r.location
    r = c.get('/go/millitop?channel=javascript:alert(1)')
    assert 'channel=' not in r.location


def _morning(c):
    from datetime import date
    body = c.get(f'/api/mavae/routines?routine=morning&day={date.today().isoformat()}').get_json()
    return body, date.today().isoformat()


def test_finishing_the_morning_routine_releases_one_star(app):
    from app.models import GoldStarAward
    c = app.test_client()
    as_member(c, 'Mykal')
    body, day = _morning(c)
    star = None
    for item in body['items']:
        r = c.post('/api/mavae/routines/check', json={'item_id': item['id'], 'child': 'Avery', 'day': day, 'done': True}).get_json()
        star = r['star'] if r['star'] else star
    assert star is True
    # checking again (or un/re-checking) never gives a second star
    first = body['items'][0]['id']
    c.post('/api/mavae/routines/check', json={'item_id': first, 'child': 'Avery', 'day': day, 'done': False})
    r = c.post('/api/mavae/routines/check', json={'item_id': first, 'child': 'Avery', 'day': day, 'done': True}).get_json()
    assert r['all_done'] and r['star'] is False
    with app.app_context():
        stars = GoldStarAward.query.filter_by(child_name='Avery').all()
        assert len(stars) == 1 and stars[0].awarded_by == 'Mavae' and 'morning routine' in stars[0].note
        assert GoldStarAward.query.filter_by(child_name='Harley').count() == 0


def test_locked_routines_need_a_grown_up_pin(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    body, day = _morning(c)
    item = body['items'][0]['id']
    assert c.post('/api/mavae/routines/settings', json={'locked': True}).get_json()['locked'] is True
    r = c.post('/api/mavae/routines/check', json={'item_id': item, 'child': 'Harley', 'day': day})
    assert r.status_code == 403 and r.get_json()['code'] == 'needs_grownup'
    # unlocking the rule itself also needs a grown-up
    assert c.post('/api/mavae/routines/settings', json={'locked': False}).status_code == 403
    assert c.post('/api/mavae/grownup/unlock', json={'parent': 'Rachel', 'pin': '0000'}).status_code == 403
    assert c.post('/api/mavae/grownup/unlock', json={'parent': 'Rachel', 'pin': '1234'}).get_json()['grownup'] == 'Rachel'
    assert c.post('/api/mavae/routines/check', json={'item_id': item, 'child': 'Harley', 'day': day}).status_code == 200
    c.post('/api/mavae/grownup/lock')
    assert c.post('/api/mavae/routines/check', json={'item_id': item, 'child': 'Harley', 'day': day, 'done': False}).status_code == 403


def test_screen_lock_needs_a_grown_up_to_undo(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    key = register(c, 'Kitchen')['device']['key']
    d = c.put(f'/api/mavae/devices/{key}', json={'settings': {'screen_lock': 'routines'}}).get_json()['device']
    assert d['settings']['screen_lock'] == 'routines'
    assert c.put(f'/api/mavae/devices/{key}', json={'settings': {'screen_lock': ''}}).status_code == 403
    assert c.put(f'/api/mavae/devices/{key}', json={'name': 'Hacked'}).status_code == 403
    c.post('/api/mavae/grownup/unlock', json={'parent': 'Rachel', 'pin': '1234'})
    assert c.put(f'/api/mavae/devices/{key}', json={'settings': {'screen_lock': ''}}).get_json()['device']['settings']['screen_lock'] == ''


def test_screen_lock_supports_mavae_app(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    key = register(c, 'Kitchen')['device']['key']
    device = c.put(f'/api/mavae/devices/{key}', json={'settings': {'screen_lock': 'mavaeapp'}}).get_json()['device']
    assert device['settings']['screen_lock'] == 'mavaeapp'
    assert c.get(f'/api/mavae/devices/{key}/poll').get_json()['device']['settings']['screen_lock'] == 'mavaeapp'
    assert c.put(f'/api/mavae/devices/{key}', json={'settings': {'screen_lock': ''}}).status_code == 403


def test_mavae_checks_routines_by_who_is_speaking(app):
    from app.services import mavae_routines
    c = app.test_client()
    as_member(c, 'Mykal')
    _morning(c)  # seeds the steps
    with app.test_request_context():
        from flask import session
        session['current_member'] = 'Mykal'
        r = mavae_routines.handle('Avery brushed her teeth', 'Mykal')
        assert r['do']['kind'] == 'routine.check' and r['do']['child'] == 'Avery' and len(r['do']['item_ids']) == 1
        r = mavae_routines.handle('Harley finished his morning routine', 'Mykal')
        assert r['do']['child'] == 'Harley' and len(r['do']['item_ids']) >= 5
        assert mavae_routines.handle('Avery has soccer at 5', 'Mykal') is None
        assert mavae_routines.handle('Avery needs to brush her teeth', 'Mykal') is None
        assert 'Still to do' in mavae_routines.handle('Is Avery done with her morning routine?', 'Mykal')['text']
        # a child's own voice: not while the routines are locked
        from app.services import gold_stars as gs
        gs.set_setting('mavae_routines_locked', '1', 'Mykal')
        r = mavae_routines.handle('I brushed my teeth', 'Avery')
        assert r['do'] is None and 'grown-up' in r['text']
        # a grown-up typing (no recognized voice, no PIN) while locked
        r = mavae_routines.handle('Avery brushed her teeth', 'Mykal')
        assert r['do'] is None and 'locked' in r['text']
        # Mavae recognized Mykal's voice
        from app.blueprints.mavae_home import note_grownup_voice
        note_grownup_voice('Mykal')
        assert mavae_routines.handle('Avery brushed her teeth', 'Mykal')['do']['kind'] == 'routine.check'


def test_routine_steps_can_be_edited_and_reordered(app):
    c = app.test_client()
    as_member(c, 'Mykal')
    body, day = _morning(c)
    ids = [i['id'] for i in body['items']]
    r = c.post(f'/api/mavae/routines/items/{ids[0]}', json={'title': 'Make your bed', 'emoji': '🛌', 'child': 'Harley'})
    assert r.status_code == 200
    r = c.post('/api/mavae/routines/reorder', json={'routine': 'morning', 'ids': [ids[2], ids[0]]})
    assert r.get_json()['ids'][:3] == [ids[2], ids[0], ids[1]]
    after, _ = _morning(c)
    first, second = after['items'][0], after['items'][1]
    assert first['id'] == ids[2] and second == {'id': ids[0], 'title': 'Make your bed', 'emoji': '🛌', 'child': 'Harley'}
    assert c.post(f'/api/mavae/routines/items/{ids[0]}', json={'title': ''}).status_code == 400
    # locked routines: changing steps needs a grown-up
    c.post('/api/mavae/routines/settings', json={'locked': True})
    assert c.post('/api/mavae/routines/reorder', json={'routine': 'morning', 'ids': ids}).status_code == 403
    assert c.post(f'/api/mavae/routines/items/{ids[1]}', json={'title': 'x'}).status_code == 403


def test_messages_reach_a_mavae_device_by_push_even_when_its_screen_is_closed(app, monkeypatch):
    import sys
    import types
    from app.models import WebPushSubscription
    from app.services import web_push
    c = app.test_client()
    as_member(c, 'Mykal')
    kitchen = register(c, 'Kitchen')['device']['key']
    kids = register(c, "Kids' room")['device']['key']
    sub = {'endpoint': 'https://push.example/abc', 'keys': {'p256dh': 'p' * 20, 'auth': 'a' * 10}}
    r = c.post('/api/notifications/webpush/subscribe', json={'subscription': sub, 'mavae_device': kids}).get_json()
    assert r['mavae_device'] == kids
    # a later sync from an ordinary Hub page keeps the device link
    c.post('/api/notifications/webpush/subscribe', json={'subscription': sub})
    with app.app_context():
        assert WebPushSubscription.query.one().mavae_device_key == kids

    sent = []
    fake = types.ModuleType('pywebpush')
    fake.WebPushException = type('WebPushException', (Exception,), {})
    fake.webpush = lambda subscription_info=None, data=None, **_: sent.append((subscription_info['endpoint'], data))
    monkeypatch.setitem(sys.modules, 'pywebpush', fake)
    monkeypatch.setattr(web_push, 'get_vapid_keys', lambda: {'private': 'x', 'public': 'y', 'subject': 'mailto:x@y.z'})
    with app.app_context():
        assert web_push.send_push_to_mavae_devices([kitchen], {'title': 'nope'}) == 0
        assert web_push.send_push_to_mavae_devices([kids], {'title': '💬 Message from Rachel', 'kind': 'mavae'}) == 1
    assert sent[0][0] == 'https://push.example/abc' and 'Message from Rachel' in sent[0][1]


def test_home_device_account_links_an_email_to_the_hidden_administrator(app, monkeypatch):
    from app.blueprints import settings as settings_bp
    calls = {}
    monkeypatch.setattr(settings_bp, '_sync_member_upsert_to_supabase', lambda **kw: calls.update(kw) or {'ok': True})
    c = app.test_client()
    as_member(c, 'Avery')
    assert c.post('/api/settings/home-device-account', json={'email': 'home@x.co'}).status_code == 403
    as_member(c, 'Rachel')
    assert c.post('/api/settings/home-device-account', json={'email': 'nope'}).status_code == 400
    r = c.post('/api/settings/home-device-account', json={'email': 'Home@X.co', 'password': 'a-long-pass'}).get_json()
    assert r['account'] == 'Administrator' and r['email'] == 'home@x.co' and r['signin_ready']
    assert calls['member_name'] == 'Administrator' and calls['member_role'] == 'admin' and calls['password'] == 'a-long-pass'
    with app.app_context():
        assert FamilyMember.query.filter_by(email='home@x.co').one().name == 'Administrator'
    assert c.get('/api/settings/home-device-account').get_json()['email'] == 'home@x.co'


def test_home_device_signin_is_a_kiosk_for_gold_stars(app):
    from app.services import gold_stars as gs
    with app.test_request_context():
        from flask import session
        session['current_member'] = 'Administrator'
        assert gs.is_parent('Administrator') is False          # no parent powers by itself
        assert gs.can_act_for_child('Administrator', 'Avery')   # kids can tap their own name
        session['poster_parent'] = 'Rachel'
        from datetime import datetime, timedelta
        session['poster_parent_until'] = (datetime.utcnow() + timedelta(minutes=3)).isoformat()
        assert gs.is_parent('Administrator') is True            # a parent's PIN unlocks it
        award = gs.award_star('Administrator', 'Avery', 'Shared')
        assert award.awarded_by == 'Rachel'                     # recorded as the parent who unlocked


def test_house_controller_goes_through_millitop_with_the_right_reach(app, monkeypatch):
    import requests
    from app.blueprints import mavae as assistant
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    seen = []

    class Reply:
        status_code = 200
        content = b'x'

        def json(self):
            return {'connected': True, 'devices': [{'id': 'light.kids', 'domain': 'light', 'name': 'Kids', 'state': 'on'}]} if seen[-1][0].endswith('devices') else {'ok': True, 'did': 'toggle'}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.append((url, json))
        return Reply()
    monkeypatch.setattr(requests, 'post', fake_post)
    c = app.test_client()
    as_member(c, 'Administrator')
    body = c.get('/api/mavae/house').get_json()
    assert body['devices'][0]['id'] == 'light.kids' and body['grownup'] is False
    assert seen[-1][1]['member']['kind'] == 'child'            # shared screen: kid reach
    as_member(c, 'Rachel')
    c.get('/api/mavae/house')
    assert seen[-1][1]['member']['is_admin'] is True
    r = c.post('/api/mavae/house/action', json={'entity_id': 'light.kids', 'action': 'toggle'}).get_json()
    assert r['ok'] and seen[-1][0] == 'https://tv.example/api/hub/home/action' and seen[-1][1]['action'] == 'toggle'


def test_house_bridge_failures_never_report_success(app, monkeypatch):
    import requests
    from app.blueprints import mavae as assistant

    c = app.test_client()
    as_member(c, 'Rachel')
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', ''))
    assert c.get('/api/mavae/house').get_json()['connected'] is False
    action = c.post('/api/mavae/house/action', json={'entity_id': 'light.kids', 'action': 'toggle'})
    assert action.status_code == 503
    assert action.get_json()['ok'] is False

    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    def offline(*args, **kwargs):
        raise requests.ConnectionError('offline')
    monkeypatch.setattr(requests, 'post', offline)
    action = c.post('/api/mavae/house/action', json={'entity_id': 'light.kids', 'action': 'toggle'})
    assert action.status_code == 503
    assert action.get_json()['ok'] is False

    class MissingEndpoint:
        status_code = 404
        content = b'not JSON'

    monkeypatch.setattr(requests, 'post', lambda *args, **kwargs: MissingEndpoint())
    result = c.get('/api/mavae/house').get_json()
    assert result['connected'] is False and 'endpoint' in result['error']


def test_password_login_with_member_opens_mavae(app):
    import hashlib
    app.config['HOMEHUB_CONFIG']['password_hash'] = hashlib.sha256(b'password').hexdigest()
    c = app.test_client()
    as_member(c, 'Rachel')
    response = c.post('/login', data={'password': 'password'})
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/mavae')


def test_extended_family_keeps_restricted_home_screen(app):
    c = app.test_client()
    as_member(c, 'Grandma')
    response = c.get('/mavae')
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/home-screen')


def test_mavae_tells_millitop_every_household_email_admins_first(app):
    from app.blueprints.mavae import _who
    with app.app_context():
        for name, email in [('Rachel', 'rachel@x.co'), ('Mykal', 'mykal@x.co'), ('Avery', 'avery@x.co'), ('Grandma', 'grandma@x.co')]:
            FamilyMember.query.filter_by(name=name).first().email = email
        db.session.commit()
    with app.test_request_context():
        from flask import session
        session['current_member'] = 'Mykal'
        who = _who('Mykal')
        assert who['member']['email'] == 'mykal@x.co'
        assert who['admin_emails'][:2] == ['rachel@x.co', 'mykal@x.co'] or who['admin_emails'][:2] == ['mykal@x.co', 'rachel@x.co']
        assert 'avery@x.co' in who['admin_emails'] and 'grandma@x.co' not in who['admin_emails']


def test_device_check_in_carries_the_signed_in_persons_unread_notifications(app):
    from app.models import AppNotification
    c = app.test_client()
    as_member(c, 'Rachel')
    key = register(c, 'Kitchen')['device']['key']
    with app.app_context():
        db.session.add(AppNotification(event_type='memo_posted', title='New memo from Mykal', message='Pizza night', target_member='Rachel',
                                       payload_json='{"url": "/home-screen?memo=3"}'))
        db.session.add(AppNotification(event_type='chore', title='For Mykal only', target_member='Mykal'))
        db.session.add(AppNotification(event_type='notice', title='For everyone', target_member=None))
        db.session.add(AppNotification(event_type='old', title='Already read', target_member='Rachel', is_read=True))
        db.session.commit()
    notes = c.get(f'/api/mavae/devices/{key}/poll').get_json()['notifications']
    assert notes['unread'] == 2 and {n['title'] for n in notes['items']} == {'New memo from Mykal', 'For everyone'}
    assert next(n for n in notes['items'] if n['title'].startswith('New memo'))['url'] == '/home-screen?memo=3'


def test_video_messages_up_to_three_minutes(app):
    kitchen, kids = app.test_client(), app.test_client()
    as_member(kitchen, 'Rachel')
    as_member(kids, 'Mykal')
    kitchen_key = register(kitchen, 'Kitchen')['device']['key']
    kids_key = register(kids, "Kids' room")['device']['key']
    clip = b'\x1aE\xdf\xa3' + bytes(range(256)) * 40          # ~10 KB "webm"

    def send(data):
        return kitchen.post('/api/mavae/messages', data=data, content_type='multipart/form-data')
    r = send({'to': kids_key, 'from_device': kitchen_key, 'video_seconds': '42', 'video': (io.BytesIO(clip), 'video.webm', 'video/webm')})
    assert r.status_code == 200, r.get_json()
    msg = next(m for m in kids.get(f'/api/mavae/devices/{kids_key}/poll').get_json()['messages'] if m['video_url'])
    assert msg['video_seconds'] == 42 and msg['audio_url'] == ''
    whole = kids.get(msg['video_url'])
    assert whole.status_code == 200 and whole.data == clip
    part = kids.get(msg['video_url'], headers={'Range': 'bytes=0-99'})        # seeking works
    assert part.status_code == 206 and part.data == clip[:100]

    assert send({'to': kids_key, 'video_seconds': '200', 'video': (io.BytesIO(clip), 'v.webm', 'video/webm')}).status_code == 400   # over 3 minutes
    assert send({'to': kids_key, 'video': (io.BytesIO(clip), 'v.exe', 'application/octet-stream')}).status_code == 400
    assert send({'to': kids_key, 'video': (io.BytesIO(b'tiny'), 'v.webm', 'video/webm')}).status_code == 400
    assert kids.get('/api/mavae/video/../app.db').status_code == 404
    assert kids.get('/api/mavae/video/v20260101-nothere.webm').status_code == 404


def test_video_calls_get_their_servers_only_when_signed_in(app, monkeypatch):
    monkeypatch.setenv('WEBRTC_STUN_URLS', 'stun:stun.example:3478')
    c = app.test_client()
    assert c.get('/api/calls/ice').status_code in (302, 401, 403)          # the sign-in gate or the route itself
    as_member(c, 'Mykal')
    assert c.get('/api/calls/ice').get_json()['ice_servers'] == [{'urls': ['stun:stun.example:3478']}]
