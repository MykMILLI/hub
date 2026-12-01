"""Mavae remembers conversations, so they can be picked up in the Mavae app or on any Mavae Home device."""
import pytest
import requests

from app import create_app, db
from app.blueprints import mavae as assistant
from app.models import FamilyMember, MavaeConversation, MavaeTurn


@pytest.fixture()
def app(tmp_path, monkeypatch):
    app = create_app({
        'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'UPLOAD_FOLDER': str(tmp_path),
        'HOMEHUB_CONFIG': {'admin_name': 'Rachel', 'family_members': ['Rachel', 'Avery']},
    })
    with app.app_context():
        db.create_all()
        db.session.add(FamilyMember(name='Rachel', role='admin', access_tier='immediate', email='r@example.com'))
        db.session.add(FamilyMember(name='Avery', role='child', access_tier='immediate'))
        db.session.commit()
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    return app


@pytest.fixture()
def model(monkeypatch):
    sent = []

    class Reply:
        status_code = 200
        content = b'x'

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.append((url, json))
        if url.endswith('/api/hub/mavae'):
            return Reply({'ok': True, 'text': f"Answer {len([s for s in sent if s[0].endswith('/api/hub/mavae')])}",
                          'mood': 'excited', 'sources': [{'title': 'Weather', 'url': 'https://wx.example/a', 'source': 'wx.example'},
                                                         {'title': 'bad', 'url': 'javascript:alert(1)'}]})
        return Reply({'ok': True})
    monkeypatch.setattr(requests, 'post', fake_post)
    return sent


def signed_in(app, name):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = name
    return c


def chat(c, message, **extra):
    r = c.post('/api/mavae/chat', json={'message': message, **extra})
    assert r.status_code == 200, r.get_data(as_text=True)
    return r.get_json()


def model_calls(sent):
    return [body for url, body in sent if url.endswith('/api/hub/mavae')]


def test_each_exchange_is_saved_with_mood_and_only_safe_sources(app, model):
    c = signed_in(app, 'Rachel')
    first = chat(c, 'What is the weather tomorrow?', surface='app')
    assert first['mood'] == 'excited'
    assert first['sources'] == [{'title': 'Weather', 'url': 'https://wx.example/a', 'source': 'wx.example'}]
    cid = first['conversation_id']
    assert first['conversation_title'] == 'What is the weather tomorrow'
    assert model_calls(model)[-1]['surface'] == 'app'

    second = chat(c, 'And on Saturday?', conversation_id=cid)
    assert second['conversation_id'] == cid
    # with no history from the page, she gets the saved conversation as history
    history = model_calls(model)[-1]['history']
    assert [h['text'] for h in history] == ['What is the weather tomorrow?', 'Answer 1']
    with app.app_context():
        convo = db.session.get(MavaeConversation, cid)
        assert convo.member_name == 'Rachel' and convo.started_on == 'app'
        assert MavaeTurn.query.filter_by(conversation_id=cid).count() == 4


def test_conversations_list_open_and_delete_belong_to_one_person(app, model):
    rachel, avery = signed_in(app, 'Rachel'), signed_in(app, 'Avery')
    cid = chat(rachel, 'Plan a family movie night')['conversation_id']
    chat(avery, 'Tell me a joke')
    mine = rachel.get('/api/mavae/conversations').get_json()['conversations']
    assert [x['title'] for x in mine] == ['Plan a family movie night'] and mine[0]['preview'] == 'Answer 1'
    assert rachel.get('/api/mavae/conversations?q=movie').get_json()['conversations'][0]['id'] == cid
    assert avery.get(f'/api/mavae/conversations/{cid}').status_code == 404
    opened = rachel.get(f'/api/mavae/conversations/{cid}').get_json()
    assert [t['role'] for t in opened['turns']] == ['user', 'assistant'] and opened['turns'][1]['sources'][0]['url'].startswith('https://')
    # Avery can't continue Rachel's conversation: hers starts fresh
    assert chat(avery, 'more', conversation_id=cid)['conversation_id'] != cid
    assert avery.post(f'/api/mavae/conversations/{cid}/delete').status_code == 404
    assert rachel.post(f'/api/mavae/conversations/{cid}/delete').get_json()['ok']
    assert rachel.get('/api/mavae/conversations').get_json()['conversations'] == []


def test_pick_up_where_we_left_off_brings_back_the_last_conversation(app, model):
    c = signed_in(app, 'Rachel')
    old = chat(c, 'Help me plan Avery’s birthday party')['conversation_id']
    calls = len(model_calls(model))
    back = chat(c, "Hey Mavae, let's pick up where we left off")
    assert len(model_calls(model)) == calls          # no model call needed
    assert back['conversation_id'] == old and 'birthday party' in back['text']
    assert [t['role'] for t in back['resume']['turns']] == ['user', 'assistant']
    fresh = signed_in(app, 'Avery')
    assert 'resume' not in chat(fresh, 'where were we?')


def test_mavae_app_page_and_manifest(app):
    c = signed_in(app, 'Rachel')
    page = c.get('/mavae/app')
    assert page.status_code == 200 and b'manifest.webmanifest' in page.data and b'mavae.js' in page.data
    m = c.get('/mavae/app/manifest.webmanifest')
    assert m.mimetype == 'application/manifest+json' and m.get_json()['start_url'] == '/mavae/app'


def test_install_files_work_signed_out_because_browsers_fetch_them_without_cookies(app):
    app.config['HOMEHUB_CONFIG'] = {**app.config['HOMEHUB_CONFIG'], 'supabase': {'auth_enabled': True}}
    c = app.test_client()
    for url in ('/manifest.webmanifest', '/mavae/app/manifest.webmanifest', '/sw.js'):
        r = c.get(url)
        assert r.status_code == 200, url
    assert c.get('/manifest.webmanifest').get_json()['start_url'] == '/'
    assert c.get('/mavae/app').status_code == 302   # the app itself still needs a sign-in
