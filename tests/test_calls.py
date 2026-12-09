"""Video calls use the signed-in person (never a name the page sends) and ring by push when no page is open."""
import pytest

from app import create_app, db
from app.models import FamilyCallSignal, FamilyMember, WebPushSubscription


@pytest.fixture()
def app(tmp_path):
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
                      'CALL_PUSH_INLINE': True,
                      'HOMEHUB_CONFIG': {'admin_name': 'Mykal', 'family_members': ['Mykal', 'Avery', 'Rachel']}})
    with app.app_context():
        db.create_all()
        for name, role in (('Mykal', 'admin'), ('Avery', 'child'), ('Rachel', 'adult')):
            db.session.add(FamilyMember(name=name, role=role, access_tier='immediate'))
        db.session.add(WebPushSubscription(member_name='Avery', endpoint='https://push.example/avery-phone', p256dh='k', auth='a'))
        db.session.commit()
    return app


def signed_in(app, name):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


@pytest.fixture()
def pushes(monkeypatch):
    sent = []
    from app.services import web_push
    monkeypatch.setattr(web_push, 'get_vapid_keys', lambda: {'private': 'p', 'subject': 'mailto:x@example.com', 'public': 'q'})
    import pywebpush
    monkeypatch.setattr(pywebpush, 'webpush', lambda **k: sent.append(k))
    return sent


def test_calls_use_the_signed_in_person(app, pushes):
    mykal, avery, rachel = signed_in(app, 'Mykal'), signed_in(app, 'Avery'), signed_in(app, 'Rachel')
    sid = mykal.post('/api/calls/session/start', json={'caller': 'Rachel', 'callee': 'Avery'}).get_json()['session_id']
    r = mykal.post('/api/calls/signal', json={'session_id': sid, 'sender': 'Rachel', 'recipient': 'Avery', 'signal_type': 'offer', 'payload': {'sdp': 'x'}})
    assert r.status_code == 200
    with app.app_context():
        assert FamilyCallSignal.query.filter_by(session_id=sid).one().sender == 'Mykal'        # not 'Rachel'

    # Rachel can't read Avery's calls, nor slip into the call
    assert rachel.get('/api/calls/signals?member=Avery').get_json()['items'] == []
    assert rachel.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Avery', 'signal_type': 'ice', 'payload': {}}).status_code == 403
    got = avery.get('/api/calls/signals?member=Avery').get_json()['items']
    assert [(i['sender'], i['signal_type']) for i in got] == [('Mykal', 'offer')]
    assert avery.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Mykal', 'signal_type': 'answer', 'payload': {}}).status_code == 200
    assert app.test_client().post('/api/calls/session/start', json={'callee': 'Avery'}).status_code in (302, 401, 403)


def test_a_call_rings_by_push_and_becomes_a_missed_call(app, pushes):
    import json
    mykal = signed_in(app, 'Mykal')
    sid = mykal.post('/api/calls/session/start', json={'callee': 'Avery'}).get_json()['session_id']
    mykal.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Avery', 'signal_type': 'ice', 'payload': {}})   # a route before the offer
    mykal.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Avery', 'signal_type': 'offer', 'payload': {}})
    mykal.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Avery', 'signal_type': 'offer', 'payload': {}})   # re-offer: no second ring
    assert len(pushes) == 1
    ring = json.loads(pushes[0]['data'])
    assert ring['kind'] == 'call' and ring['title'] == '📹 Mykal is calling' and ring['tag'] == f'call-{sid}' and ring['sticky'] is True
    assert pushes[0]['subscription_info']['endpoint'] == 'https://push.example/avery-phone' and pushes[0]['ttl'] == 60
    assert pushes[0]['headers'] == {'Urgency': 'high'}

    mykal.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Avery', 'signal_type': 'end', 'payload': {}})
    missed = json.loads(pushes[1]['data'])
    assert missed['kind'] == 'call-missed' and missed['tag'] == f'call-{sid}'
    from app.models import AppNotification
    with app.app_context():
        assert AppNotification.query.filter_by(event_type='video_call', target_member='Avery').count() == 1


def test_an_answered_call_is_not_missed(app, pushes):
    mykal, avery = signed_in(app, 'Mykal'), signed_in(app, 'Avery')
    sid = mykal.post('/api/calls/session/start', json={'callee': 'Avery'}).get_json()['session_id']
    mykal.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Avery', 'signal_type': 'offer', 'payload': {}})
    avery.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Mykal', 'signal_type': 'answer', 'payload': {}})
    mykal.post('/api/calls/signal', json={'session_id': sid, 'recipient': 'Avery', 'signal_type': 'end', 'payload': {}})
    assert len(pushes) == 1                                   # only the ring
