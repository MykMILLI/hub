"""MILLITOP TV <-> Home Hub: one-time sign-in links and Mavae."""
import pytest

from app import create_app, db
from app.models import FamilyMember
from app.services.supabase_service import supabase_service


def make_app(supabase_auth=True):
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite://',
        'HOMEHUB_CONFIG': {
            'admin_name': 'Administrator',
            'family_members': ['Mykal'],
            'supabase': {'enabled': True, 'auth_enabled': supabase_auth, 'url': 'http://supabase.test:8000', 'anon_key': 'anon'},
        },
        'WTF_CSRF_ENABLED': False,
        'SECRET_KEY': 'test',
    })
    with app.app_context():
        db.create_all()
        db.session.add(FamilyMember(name='Mykal', email='mykal@x.co', role='admin'))
        db.session.commit()
    return app


@pytest.fixture()
def client(monkeypatch):
    app = make_app()
    monkeypatch.setattr(supabase_service, 'provision_or_update_member_user', lambda **_: None)
    return app.test_client()


def test_handoff_signs_the_member_in(client, monkeypatch):
    monkeypatch.setattr(supabase_service, 'verify_token_hash', lambda token: {
        'ok': True, 'access_token': 'at', 'refresh_token': 'rt',
        'user': {'id': 'u1', 'email': 'mykal@x.co'},
    })
    resp = client.post('/api/supabase/auth/handoff', json={'token_hash': 'abcdefghijklmnopqrstuvwx', 'next': '/calendar'})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data['ok'] is True
    assert data['next'] == '/calendar'
    with client.session_transaction() as s:
        assert s['current_member'] == 'Mykal'
        assert s['supabase_email'] == 'mykal@x.co'


def test_handoff_rejects_expired_links_and_unsafe_next(client, monkeypatch):
    monkeypatch.setattr(supabase_service, 'verify_token_hash', lambda token: {'ok': False, 'error': 'expired'})
    assert client.post('/api/supabase/auth/handoff', json={'token_hash': 'abcdefghijklmnopqrstuvwx'}).status_code == 401
    monkeypatch.setattr(supabase_service, 'verify_token_hash', lambda token: {
        'ok': True, 'access_token': 'at', 'user': {'id': 'u1', 'email': 'mykal@x.co'},
    })
    data = client.post('/api/supabase/auth/handoff', json={'token_hash': 'abcdefghijklmnopqrstuvwx', 'next': '//evil.example'}).get_json()
    assert data['next'] == '/'


def test_handoff_page_is_public(client):
    assert client.get('/auth/handoff').status_code == 200


def test_go_millitop_carries_a_one_time_token(client, monkeypatch):
    with client.session_transaction() as s:
        s['current_member'] = 'Mykal'
        s['supabase_user_id'] = 'u1'
        s['supabase_email'] = 'mykal@x.co'
    monkeypatch.setattr(supabase_service, 'one_time_sign_in_hash', lambda email: 'hash123' if email == 'mykal@x.co' else None)
    resp = client.get('/go/millitop')
    assert resp.status_code == 302
    assert resp.headers['Location'].endswith('/app/?sso=hash123')


def test_mavae_needs_a_member_and_forwards_with_the_bridge_key(client, monkeypatch):
    assert client.post('/api/mavae/chat', json={'message': 'hi'}).status_code == 401
    with client.session_transaction() as s:
        s['current_member'] = 'Mykal'
        s['supabase_user_id'] = 'u1'
    monkeypatch.setenv('MILLITOP_BRIDGE_KEY', 'test-bridge-key-' + 'x' * 32)
    monkeypatch.setenv('MILLITOP_API_URL', 'https://tv.example')
    calls = {}

    class Reply:
        status_code = 200
        content = b'x'

        def json(self):
            return {'text': 'Here you go.', 'actions': [
                {'label': 'Open Calendar', 'url': '/calendar', 'open': True},
                {'label': 'Bad', 'url': 'https://evil.example'},
            ]}

    def fake_post(url, json=None, headers=None, timeout=None):
        calls[url] = {'key': headers['x-hub-key'], 'member': json['member']}
        return Reply()

    monkeypatch.setattr('app.blueprints.mavae.requests.post', fake_post)
    data = client.post('/api/mavae/chat', json={'message': 'tell me a fun fact about owls', 'page': '/'}).get_json()
    answer = calls['https://tv.example/api/hub/mavae']
    assert answer['key'] == 'test-bridge-key-' + 'x' * 32
    assert answer['member']['name'] == 'Mykal'
    assert all(c['key'] == 'test-bridge-key-' + 'x' * 32 for c in calls.values())
    assert data['actions'] == [{'label': 'Open Calendar', 'url': '/calendar', 'open': True}]
