"""Long messages to Mavae: people paste a lot of context, and nothing under
12,000 characters may be cut on the way to her or when it is saved."""
import pytest

from app import create_app, db
from app.models import FamilyMember, MavaeTurn


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite://',
        'SECRET_KEY': 'test',
        'UPLOAD_FOLDER': str(tmp_path),
        'HOMEHUB_CONFIG': {'admin_name': 'Rachel', 'family_members': ['Rachel']},
    })
    with app.app_context():
        db.create_all()
        if not FamilyMember.query.filter_by(name='Rachel').first():
            db.session.add(FamilyMember(name='Rachel', role='admin', access_tier='immediate'))
        db.session.commit()
    return app


def test_long_messages_reach_mavae_whole_and_are_saved_whole(app, monkeypatch):
    import requests
    from app.blueprints import mavae as assistant
    c = app.test_client()
    with c.session_transaction() as session:
        session['current_member'] = 'Rachel'
    monkeypatch.setattr(assistant, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    sent = {}

    class Reply:
        status_code = 200
        content = b'x'

        def json(self):
            return {'text': 'Got it, thanks for all the detail.', 'actions': []}

    def fake_post(url, json=None, headers=None, timeout=None, **_):
        if url.endswith('/api/hub/mavae'):
            sent['message'] = json['message']
            sent['history'] = json.get('history') or []
        return Reply()

    monkeypatch.setattr(requests, 'post', fake_post)
    long_text = ('Here is the background for my class plan. ' + 'detail ' * 1300).strip()
    assert 9000 < len(long_text) < 12000
    c.post('/api/mavae/chat', json={'message': long_text})
    assert sent['message'] == long_text
    with app.app_context():
        saved = MavaeTurn.query.filter_by(role='user').order_by(MavaeTurn.id.desc()).first()
        assert saved is not None and saved.text == long_text

    c.post('/api/mavae/chat', json={'message': 'And one more thing.',
                                    'history': [{'role': 'user', 'text': long_text[:3900]}]})
    assert any(len(m['text']) >= 3900 for m in sent['history'])
