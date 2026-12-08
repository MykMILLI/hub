"""The Mavae app shows the signed-in person's picture (MILLITOP TV's when there is one) and links to the other apps."""
import pytest

from app import create_app, db
from app.blueprints import mavae as mavae_bp
from app.models import FamilyMember

PNG = 'data:image/png;base64,iVBORw0KGgo='
OWN = 'data:image/jpeg;base64,/9j/4AAQ'


@pytest.fixture()
def client(tmp_path):
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
                      'HOMEHUB_CONFIG': {'admin_name': 'Mykal', 'family_members': ['Mykal', 'Avery']}})
    with app.app_context():
        db.create_all()
        db.session.add(FamilyMember(name='Mykal', role='admin', access_tier='immediate', avatar=OWN))
        db.session.add(FamilyMember(name='Avery', role='child', access_tier='immediate'))
        db.session.commit()
    mavae_bp._ME_CACHE.clear()
    return app.test_client()


def sign_in(client, name, email=''):
    with client.session_transaction() as s:
        s['current_member'] = name
        if email:
            s['supabase_email'] = email


def test_needs_a_signed_in_person(client):
    assert client.get('/api/mavae/avatar').status_code == 401


def test_millitop_picture_wins_then_home_hub_then_none(client, monkeypatch):
    sign_in(client, 'Mykal', 'm@example.com')
    monkeypatch.setattr(mavae_bp, '_ears_call', lambda path, member, body, timeout=30: ({'avatar': PNG}, 200))
    got = client.get('/api/mavae/avatar').get_json()
    assert got['avatar'] == PNG and got['one_click'] is True and got['name'] == 'Mykal'
    mavae_bp._ME_CACHE.clear()
    monkeypatch.setattr(mavae_bp, '_ears_call', lambda path, member, body, timeout=30: ({'avatar': None}, 200))
    assert client.get('/api/mavae/avatar').get_json()['avatar'] == OWN
    sign_in(client, 'Avery')
    assert client.get('/api/mavae/avatar').get_json()['avatar'] == ''


def test_a_broken_millitop_never_breaks_the_page(client, monkeypatch):
    sign_in(client, 'Mykal')
    monkeypatch.setattr(mavae_bp, '_ears_call', lambda path, member, body, timeout=30: ({'ok': False}, 502))
    got = client.get('/api/mavae/avatar').get_json()
    assert got['ok'] and got['avatar'] == OWN and got['one_click'] is False


def test_the_page_has_the_avatar_and_app_links(client):
    sign_in(client, 'Mykal')
    html = client.get('/mavae/app').get_data(as_text=True)
    for needle in ('id="meBtn"', 'href="/go/millitop"', 'href="/go/drive"', 'href="/"'):
        assert needle in html


def test_the_avatar_does_not_take_over_the_home_screen_settings(client):
    sign_in(client, 'Mykal')
    me = client.get('/api/mavae/me').get_json()             # mavae_home: personal settings for the home screen
    assert 'me' in me and 'prefs' in me['me']
