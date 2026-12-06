"""Mavae devices are recognised (no duplicates), can be tidied up, messages follow the
person, the bell clears, and each person's screen layout is saved safely."""
from datetime import datetime, timedelta

import pytest

from app import create_app, db
from app.models import AppNotification, FamilyMember, MavaeDevice, MavaeMessage

FP = 'a' * 64


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
        'HOMEHUB_CONFIG': {'admin_name': 'Rachel', 'family_members': ['Rachel', 'Mykal', 'Avery']},
    })
    with app.app_context():
        db.create_all()
        for name, role in [('Rachel', 'admin'), ('Mykal', 'admin'), ('Avery', 'child')]:
            db.session.add(FamilyMember(name=name, role=role, access_tier='immediate'))
        db.session.commit()
    return app


def screen(app, name='Mykal'):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


def reg(c, **body):
    r = c.post('/api/mavae/devices/register', json=body).get_json()
    assert r['ok'], r
    return r['device']


def go_quiet(app, key, days=0, minutes=10):
    with app.app_context():
        d = MavaeDevice.query.filter_by(device_key=key).first()
        d.last_seen_at = datetime.utcnow() - timedelta(days=days, minutes=minutes)
        db.session.commit()


def test_same_screen_is_recognised_by_cookie_then_fingerprint(app):
    c = screen(app)
    first = reg(c, name='Kitchen', fingerprint=FP, agent='Edge on Windows')
    assert reg(c)['key'] == first['key']                      # saved key lost: the cookie remembers
    c.delete_cookie('mavae_device')
    go_quiet(app, first['key'])
    again = reg(c, fingerprint=FP)                            # key and cookie lost: the fingerprint does
    assert again['key'] == first['key'] and again['agent'] == 'Edge on Windows'
    with app.app_context():
        assert MavaeDevice.query.count() == 1


def test_two_identical_tablets_on_at_once_stay_separate(app):
    a, b = screen(app), screen(app)
    one = reg(a, name='Kitchen', fingerprint=FP)
    two = reg(b, name='Kids', fingerprint=FP)                 # same model, but the first one is on right now
    assert one['key'] != two['key']
    listed = screen(app, 'Rachel').get('/api/mavae/devices/manage').get_json()
    assert listed['duplicates'] == 0


def test_admin_tidies_duplicates_and_quiet_screens(app):
    old = screen(app)
    d1 = reg(old, name='Mavae Home 1', fingerprint=FP)
    go_quiet(app, d1['key'])
    old.delete_cookie('mavae_device')
    with app.app_context():   # a duplicate made before fingerprints existed: same name, no fingerprint
        db.session.add(MavaeDevice(device_key='dupe', name='Mavae Home 1', last_seen_at=datetime.utcnow() - timedelta(days=3)))
        db.session.add(MavaeDevice(device_key='attic', name='Attic', last_seen_at=datetime.utcnow() - timedelta(days=60)))
        db.session.add(MavaeMessage(device_id=MavaeDevice.query.filter_by(device_key='dupe').first().id, text='hello'))
        db.session.commit()
    rachel = screen(app, 'Rachel')
    info = rachel.get('/api/mavae/devices/manage').get_json()
    assert info['can_manage'] and info['duplicates'] == 1 and info['stale'] == 1
    dupe = next(d for d in info['devices'] if d['key'] == 'dupe')
    assert dupe['duplicate_of'] == d1['key'] and dupe['messages'] == 1
    assert screen(app, 'Avery').post('/api/mavae/devices/cleanup', json={}).status_code == 403
    r = rachel.post('/api/mavae/devices/cleanup', json={'stale': True}).get_json()
    assert r['merged'] == 1 and r['removed'] >= 1
    keys = [d['key'] for d in rachel.get('/api/mavae/devices').get_json()['devices']]
    assert 'dupe' not in keys and 'attic' not in keys
    with app.app_context():   # the duplicate's messages moved to the screen that was kept
        kept = MavaeDevice.query.filter_by(device_key=d1['key']).first()
        assert MavaeMessage.query.filter_by(device_id=kept.id, text='hello').count() == 1


def test_merge_and_remove_one_device(app):
    a, b = screen(app), screen(app)
    k1, k2 = reg(a, name='Kitchen')['key'], reg(b, name='Kitchen copy')['key']
    rachel = screen(app, 'Rachel')
    assert rachel.post(f'/api/mavae/devices/{k2}/merge', json={'into': k1}).get_json()['ok']
    assert [d['key'] for d in rachel.get('/api/mavae/devices').get_json()['devices']] == [k1]
    assert rachel.post(f'/api/mavae/devices/{k1}/retire').get_json()['ok']


def test_a_message_to_a_person_follows_them(app):
    kitchen, office = screen(app, 'Rachel'), screen(app, 'Mykal')
    k_key = reg(kitchen, name='Kitchen')['key']
    reg(office, name='Office')
    sent = kitchen.post('/api/mavae/messages', data={'to': 'person:Mykal', 'text': 'Call me back', 'from': 'Rachel', 'from_device': k_key}).get_json()
    assert sent['ok'] and sent['sent_to'] == ['Mykal']
    # Mykal signs in on a brand-new screen later: the message is there too
    later = screen(app, 'Mykal')
    new_key = reg(later, name='Garage')['key']
    inbox = later.get(f'/api/mavae/devices/{new_key}/poll').get_json()
    assert [m['text'] for m in inbox['messages']] == ['Call me back'] and inbox['messages'][0]['to'] == 'Mykal'
    later.post(f"/api/mavae/messages/{inbox['messages'][0]['id']}/read")
    again = office.get(f"/api/mavae/devices/{reg(office)['key']}/poll").get_json()
    assert again['messages'][0]['read']                       # read on one screen = read everywhere
    mine = kitchen.get(f'/api/mavae/devices/{k_key}/poll').get_json()
    assert [m['text'] for m in mine['sent']] == ['Call me back']   # Rachel sees what she sent


def test_bell_clear_one_and_clear_all(app):
    c = screen(app, 'Mykal')
    key = reg(c, name='Kitchen')['key']
    with app.app_context():
        db.session.add_all([AppNotification(event_type='memo', title='For everyone'), AppNotification(event_type='chore', title='Mine', target_member='Mykal'),
                            AppNotification(event_type='chore', title='Not mine', target_member='Rachel')])
        db.session.commit()
        everyone = AppNotification.query.filter_by(title='For everyone').first().id
        not_mine = AppNotification.query.filter_by(title='Not mine').first().id
    titles = lambda cl, k: [n['title'] for n in cl.get(f'/api/mavae/devices/{k}/poll').get_json()['notifications']['items']]
    assert sorted(titles(c, key)) == ['For everyone', 'Mine']
    assert c.post(f'/api/mavae/notifications/{not_mine}/clear').status_code == 404
    assert c.post(f'/api/mavae/notifications/{everyone}/clear').get_json()['ok']
    assert titles(c, key) == ['Mine']
    rachel = screen(app, 'Rachel')
    assert 'For everyone' in titles(rachel, reg(rachel)['key'])   # cleared for Mykal only
    r = c.post('/api/mavae/notifications/clear-all', json={'device': key}).get_json()
    assert r['cleared'] == 1 and titles(c, key) == []


def test_layouts_and_pages_are_saved_per_person_and_cleaned(app):
    c = screen(app, 'Mykal')
    me = c.put('/api/mavae/me', json={'prefs': {
        'layouts': {'bedtime': [{'id': 'clock', 'w': 9, 'h': 0}, {'id': 'evil<script>'}, {'id': 'clock'}, {'id': 'sounds', 'w': 1, 'h': 2}], 'party': []},
        'hidden_pages': ['cameras', 'now', 'nope'], 'cam_autoplay': False}}).get_json()['me']['prefs']
    assert me['layouts'] == {'bedtime': [{'id': 'clock', 'w': 3, 'h': 1}, {'id': 'sounds', 'w': 1, 'h': 2}]}
    assert me['hidden_pages'] == ['cameras'] and me['cam_autoplay'] is False
    assert screen(app, 'Rachel').get('/api/mavae/me').get_json()['me']['prefs']['layouts'] == {}


def test_on_android_phone_commands_become_phone_plans(app, monkeypatch):
    import requests
    monkeypatch.setattr(requests, 'post', lambda *a, **k: (_ for _ in ()).throw(AssertionError('no model call needed')))
    c = screen(app, 'Mykal')
    r = c.post('/api/mavae/chat', json={'message': 'set a timer for 10 minutes', 'surface': 'android'}).get_json()
    assert r['do'] == {'kind': 'phone', 'action': 'timer', 'seconds': 600, 'label': '', 'say': r['text']}
    assert 'Timer set' in r['text'] and r['conversation_id']           # saved like any other chat
    call = c.post('/api/mavae/chat', json={'message': 'call Rachel', 'surface': 'android'}).get_json()
    assert call['do']['action'] == 'call' and call['do']['to'] == 'Rachel'
