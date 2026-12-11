"""The Mavae Android app: walkie-talkie clips, the phone's event feed, and app updates."""
import io
import json
import os

import pytest

from app import create_app, db
from app.models import AppNotification, FamilyMember

FAMILY = ['Mykal', 'Avery', 'Rachel']


@pytest.fixture()
def app(tmp_path):
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
                      'CALL_PUSH_INLINE': True, 'HOMEHUB_CONFIG': {'admin_name': 'Mykal', 'family_members': FAMILY}})
    with app.app_context():
        db.create_all()
        for n in FAMILY:
            db.session.add(FamilyMember(name=n, role='admin' if n == 'Mykal' else 'adult', access_tier='immediate'))
        db.session.commit()
    return app


def who(app, name):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


def clip(c, to, data=b'\x00' * 2000, name='talk.m4a', seconds='3.2'):
    return c.post('/api/talk', data={'to': to, 'seconds': seconds, 'audio': (io.BytesIO(data), name)}, content_type='multipart/form-data')


def test_walkie_talkie_clips_go_to_the_right_people(app):
    mykal, avery, rachel = who(app, 'Mykal'), who(app, 'Avery'), who(app, 'Rachel')
    assert app.test_client().post('/api/talk').status_code in (302, 401, 403)
    assert clip(mykal, '').status_code == 400                                   # nobody picked
    assert clip(mykal, 'Avery', data=b'x').status_code == 400                    # too short
    assert clip(mykal, 'Avery', name='talk.exe').status_code == 400
    r = clip(mykal, 'Avery,Rachel,Nobody,Mykal').get_json()
    assert r['ok'] and r['sent'] == ['Avery', 'Rachel']
    first = avery.get('/api/phone/events').get_json()                            # first look only starts the count
    assert first['talk'] == [] and first['talk_top'] > 0
    clip(rachel, 'Avery')
    ev = avery.get(f"/api/phone/events?note={first['note_top']}&talk={first['talk_top']}").get_json()
    assert [t['from'] for t in ev['talk']] == ['Rachel'] and ev['talk'][0]['seconds'] == 3.2
    cid = ev['talk'][0]['id']
    assert avery.get(f'/api/talk/clip/{cid}').status_code == 200
    assert mykal.get(f'/api/talk/clip/{cid}').status_code == 404                 # not his
    assert avery.post(f'/api/talk/clip/{cid}/heard').get_json()['ok']
    again = avery.get(f"/api/phone/events?note={first['note_top']}&talk={first['talk_top']}").get_json()
    assert again['talk'] == []                                                   # heard: not played twice
    recent = mykal.get('/api/talk/recent').get_json()
    assert recent['clips'][0]['to'] == 'Avery, Rachel' and 'Avery' in recent['family']


def test_phone_events_carry_calls_and_notices(app):
    mykal, avery = who(app, 'Mykal'), who(app, 'Avery')
    start = avery.get('/api/phone/events').get_json()
    with app.app_context():
        db.session.add(AppNotification(event_type='chat_message', title='💬 Mykal', message='Dinner at 6', target_member='Avery', created_by='Mykal'))
        db.session.add(AppNotification(event_type='memo_posted', title='Memo for Rachel', message='x', target_member='Rachel'))
        db.session.commit()
    ev = avery.get(f"/api/phone/events?note={start['note_top']}&talk={start['talk_top']}").get_json()
    assert [n['message'] for n in ev['notes']] == ['Dinner at 6']
    room = mykal.post('/api/calls/rooms', json={'invite': ['Avery'], 'kind': 'voice'}).get_json()['room']
    ev = avery.get(f"/api/phone/events?wait=5&note={ev['note_top']}&talk={ev['talk_top']}").get_json()
    assert ev['ringing'][0]['room'] == room and ev['ringing'][0]['kind'] == 'voice'


def test_app_update_info_comes_from_the_build_script(app, tmp_path):
    apps = tmp_path / 'apps'
    apps.mkdir()
    apk = b'PK\x03\x04' + b'x' * 5000
    (apps / 'mavae-android.apk').write_bytes(apk)
    (apps / 'mavae-android.json').write_text(json.dumps({'version': '1.4.0', 'build': 7, 'sha256': 'a' * 64, 'size': len(apk)}))
    info = who(app, 'Avery').get('/api/mavae/android').get_json()
    assert info['build'] == 7 and info['version'] == '1.4.0' and info['sha256'] == 'a' * 64
    assert who(app, 'Avery').get('/api/phone/events').get_json()['app']['build'] == 7
    (apps / 'mavae-android.apk').write_bytes(apk + b'more')                     # replaced by hand: no stale version
    assert 'build' not in who(app, 'Avery').get('/api/mavae/android').get_json()


def test_fitness_page_brings_bluetooth_for_the_app(app):
    """Inside the Mavae app the treadmill and straps use the phone's Bluetooth (static/js/mavae_ble.js)."""
    page = who(app, 'Avery').get('/fitness').get_data(as_text=True)
    assert page.index('mavae_ble.js') < page.index('ifit_ble.js')


def test_mavae_messages_inbox_and_phone_notices(app):
    """The app's Messages tab is your Mavae messages: sent to you on any device, and what you sent."""
    mykal, rachel = who(app, 'Mykal'), who(app, 'Rachel')
    assert mykal.get('/mavae/messages').status_code == 200
    start = mykal.get('/api/phone/events').get_json()
    r = rachel.post('/api/mavae/messages', data={'to': 'person:Mykal', 'kind': 'message', 'text': 'Grab milk', 'from': 'Rachel'},
                    content_type='multipart/form-data').get_json()
    assert r['ok'], r
    box = mykal.get('/api/mavae/inbox').get_json()
    assert [m['text'] for m in box['messages']] == ['Grab milk'] and box['unread'] == 1
    assert mykal.get('/api/mavae/inbox?count=1').get_json() == {'ok': True, 'unread': 1}
    assert rachel.get('/api/mavae/inbox').get_json()['sent'][0]['recipients'] == ['Mykal']
    ev = mykal.get(f"/api/phone/events?note={start['note_top']}&talk={start['talk_top']}&msg={start['msg_top']}").get_json()
    assert ev['msgs'][0]['from'] == 'Rachel' and ev['msgs'][0]['text'] == 'Grab milk'
    mykal.post(f"/api/mavae/messages/{box['messages'][0]['id']}/read")
    assert mykal.get('/api/mavae/inbox?count=1').get_json()['unread'] == 0


def test_hey_mavae_is_answered_by_the_app_page(app):
    page = who(app, 'Mykal').get('/mavae/app').get_data(as_text=True)
    assert 'data-mavae-host="app"' in page and 'mavae:ears' in page and 'id="earBtn"' in page
    assert 'js/mavae.js?v=' in page and 'js/mavae_mic.js?v=' in page       # never an old cached copy of her ears
