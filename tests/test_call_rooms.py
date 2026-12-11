"""Group calls: rooms, ringing, joining late, leaving, missed calls, and the MILLITOP TV bridge."""
import json

import pytest

from app import create_app, db
from app.models import AppNotification, FamilyMember, WebPushSubscription

FAMILY = ['Mykal', 'Avery', 'Rachel', 'Jordan']


@pytest.fixture()
def app(tmp_path):
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
                      'CALL_PUSH_INLINE': True, 'HOMEHUB_CONFIG': {'admin_name': 'Mykal', 'family_members': FAMILY}})
    with app.app_context():
        db.create_all()
        for n in FAMILY:
            db.session.add(FamilyMember(name=n, role='admin' if n == 'Mykal' else 'adult', access_tier='immediate'))
            db.session.add(WebPushSubscription(member_name=n, endpoint=f'https://push.example/{n}', p256dh='k', auth='a'))
        db.session.commit()
    return app


@pytest.fixture()
def pushes(monkeypatch):
    sent = []
    from app.services import web_push
    monkeypatch.setattr(web_push, 'get_vapid_keys', lambda: {'private': 'p', 'subject': 'mailto:x@example.com', 'public': 'q'})
    import pywebpush
    monkeypatch.setattr(pywebpush, 'webpush', lambda **k: sent.append((k['subscription_info']['endpoint'].rsplit('/', 1)[1], json.loads(k['data']))))
    return sent


def who(app, name):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


def sigs(c, kind=None):
    items = c.get('/api/calls/signals').get_json()['items']
    return [(i['sender'], i['signal_type']) for i in items if kind is None or i['signal_type'] == kind]


def test_group_call_rings_everyone_and_people_join_and_leave(app, pushes):
    mykal, avery, rachel = who(app, 'Mykal'), who(app, 'Avery'), who(app, 'Rachel')
    r = mykal.post('/api/calls/rooms', json={'invite': ['Avery', 'Rachel', 'Mykal', 'Nobody'], 'kind': 'voice'}).get_json()
    room = r['room']
    assert r['ok'] and r['people'] == ['Mykal', 'Avery', 'Rachel'] and r['kind'] == 'voice'
    assert sorted(p[0] for p in pushes) == ['Avery', 'Rachel']
    assert pushes[0][1]['title'].startswith('📞 Mykal is calling (with ')
    assert sigs(avery, 'invite') == [('Mykal', 'invite')]

    a = avery.post(f'/api/calls/rooms/{room}/join').get_json()
    assert a['joined'] == ['Mykal']                                    # Avery offers to Mykal
    assert avery.post(f'/api/calls/rooms/{room}/signal', json={'to': 'Mykal', 'type': 'offer', 'payload': {'sdp': 'a'}}).get_json()['ok']
    assert sigs(avery, 'invite') == []                                 # answered: no more ringing
    assert ('Avery', 'offer') in sigs(mykal)

    late = rachel.post(f'/api/calls/rooms/{room}/join').get_json()   # joins late: offers to both
    assert sorted(late['joined']) == ['Avery', 'Mykal']
    rachel.post(f'/api/calls/rooms/{room}/signal', json={'to': 'Avery', 'type': 'offer', 'payload': {}})
    assert ('Rachel', 'offer') in sigs(avery)                         # not hidden though Avery already answered someone

    jordan = who(app, 'Jordan')
    assert jordan.post(f'/api/calls/rooms/{room}/join').status_code == 403
    assert jordan.post(f'/api/calls/rooms/{room}/signal', json={'to': 'Avery', 'type': 'offer'}).status_code == 403
    mykal.post(f'/api/calls/rooms/{room}/invite', json={'invite': ['Jordan']})
    assert sigs(jordan, 'invite') == [('Mykal', 'invite')]           # added mid-call

    avery.post(f'/api/calls/rooms/{room}/leave')
    assert ('Avery', 'end') in sigs(mykal)                            # the others drop Avery's tile; the call goes on
    assert mykal.post(f'/api/calls/rooms/{room}/heartbeat').get_json()['ended'] is False
    rachel.post(f'/api/calls/rooms/{room}/leave')
    out = mykal.post(f'/api/calls/rooms/{room}/leave').get_json()
    assert out['ended'] is True
    missed = [p for p in pushes if p[1]['kind'] == 'call-missed']
    assert [m[0] for m in missed] == ['Jordan']                       # never answered
    with app.app_context():
        assert AppNotification.query.filter_by(event_type='video_call', target_member='Jordan').count() == 1
    assert sigs(jordan, 'invite') == []                               # stops ringing


def test_everyone_says_no_ends_the_call(app, pushes):
    mykal, avery = who(app, 'Mykal'), who(app, 'Avery')
    room = mykal.post('/api/calls/rooms', json={'invite': ['Avery']}).get_json()['room']
    out = avery.post(f'/api/calls/rooms/{room}/decline', json={'reason': 'busy'}).get_json()
    assert out['ended'] is True and ('Avery', 'decline') in sigs(mykal)
    assert not [p for p in pushes if p[1]['kind'] == 'call-missed']    # a no isn't a missed call
    assert mykal.post('/api/calls/rooms', json={'invite': FAMILY[1:] + ['A', 'B', 'C']}).status_code == 200   # unknown names dropped


def test_millitop_tv_bridge_calls_and_notifications(app, pushes, monkeypatch):
    from app.blueprints import drive_bridge
    monkeypatch.setattr(drive_bridge, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    tv, key = app.test_client(), {'x-hub-key': 'k' * 30}
    assert tv.post('/api/bridge/calls', json={'name': 'Avery'}).status_code == 401
    first = tv.post('/api/bridge/calls', json={'name': 'avery', 'action': 'poll'}, headers=key).get_json()
    assert first['found'] and first['notes'] == []                     # a first look only starts the count
    with app.app_context():
        db.session.add(AppNotification(event_type='chat_message', title='Mykal: dinner?', message='', target_member='Avery'))
        db.session.add(AppNotification(event_type='chat_message', title='For Rachel', message='', target_member='Rachel'))
        db.session.commit()
    room = who(app, 'Mykal').post('/api/calls/rooms', json={'invite': ['Avery'], 'kind': 'video'}).get_json()['room']
    p = tv.post('/api/bridge/calls', json={'name': 'Avery', 'action': 'poll', 'after_note': first['note_cursor']}, headers=key).get_json()
    assert [n['title'] for n in p['notes']] == ['Mykal: dinner?'] and p['signals'][0]['signal_type'] == 'invite'
    j = tv.post('/api/bridge/calls', json={'name': 'Avery', 'action': 'join', 'room': room}, headers=key).get_json()
    assert j['ok'] and j['joined'] == ['Mykal']
    s = tv.post('/api/bridge/calls', json={'name': 'Avery', 'action': 'signal', 'room': room, 'to': 'Mykal', 'type': 'offer', 'payload': {'sdp': 'x'}}, headers=key)
    assert s.get_json()['ok']
    assert 'ice_servers' in tv.post('/api/bridge/calls', json={'name': 'Avery', 'action': 'ice'}, headers=key).get_json()
    fam = tv.post('/api/bridge/calls', json={'name': 'Avery', 'action': 'family'}, headers=key).get_json()['family']
    assert 'Avery' not in fam and 'Mykal' in fam


def test_phone_asks_who_is_ringing_it(app, pushes):
    """The Mavae Android app rings the phone from /api/calls/ringing when the app is closed."""
    mykal, avery, rachel = who(app, 'Mykal'), who(app, 'Avery'), who(app, 'Rachel')
    assert app.test_client().get('/api/calls/ringing').status_code in (302, 401, 403)
    assert avery.get('/api/calls/ringing').get_json()['ringing'] == []
    room = mykal.post('/api/calls/rooms', json={'invite': ['Avery', 'Rachel'], 'kind': 'video'}).get_json()['room']
    ring = avery.get('/api/calls/ringing').get_json()['ringing']
    assert ring == [{'room': room, 'from': 'Mykal', 'kind': 'video', 'others': ['Rachel']}]
    assert mykal.get('/api/calls/ringing').get_json()['ringing'] == []          # the caller isn't rung
    avery.post(f'/api/calls/rooms/{room}/decline')
    assert avery.get('/api/calls/ringing?wait=0&have=' + room).get_json()['ringing'] == []   # said no: the phone stops
    assert rachel.get('/api/calls/ringing').get_json()['ringing'][0]['room'] == room
    rachel.post(f'/api/calls/rooms/{room}/join')
    assert rachel.get('/api/calls/ringing').get_json()['ringing'] == []         # answered on another device


def test_ice_servers_fall_back_to_public_stun(app, monkeypatch):
    for k in ('WEBRTC_STUN_URLS', 'WEBRTC_TURN_URLS', 'WEBRTC_TURN_USERNAME', 'WEBRTC_TURN_PASSWORD'):
        monkeypatch.delenv(k, raising=False)
    ice = who(app, 'Avery').get('/api/calls/ice').get_json()['ice_servers']
    assert ice and ice[0]['urls'][0].startswith('stun:')
