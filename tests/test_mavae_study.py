"""Mavae's study and story proxy: who MILLITOP is told is asking, and what a
child may (not) do on a shared screen."""
import base64
import json

import pytest
import requests

from app import create_app, db
from app.models import FamilyMember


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
        db.session.add(FamilyMember(name='Rachel', role='admin', access_tier='immediate', email='rachel@family.example'))
        db.session.add(FamilyMember(name='Avery', role='child', access_tier='immediate'))
        db.session.add(FamilyMember(name='Harley', role='child', access_tier='immediate'))
        db.session.commit()
    return app


class Reply:
    def __init__(self, body=None, status=200, ctype='application/json', content=b''):
        self.status_code, self._body, self.content = status, body or {}, content
        self.headers = {'Content-Type': ctype}

    def json(self):
        return self._body


@pytest.fixture()
def sent(monkeypatch):
    from app.blueprints import mavae_study
    monkeypatch.setattr(mavae_study, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None, params=None, data=None, **_):
        calls.append({'url': url, 'json': json, 'headers': headers, 'timeout': timeout, 'params': params, 'data': data})
        if url.endswith('/speech'):
            return Reply(ctype='audio/mpeg', content=b'mp3')
        return Reply({'story': {'id': 's1'}, 'part': {'segments': []}})

    monkeypatch.setattr(requests, 'post', fake_post)
    return calls


def client(app, member):
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = member
    return c


def test_a_grown_up_can_start_a_story_for_a_child_who_has_no_email(app, sent):
    r = client(app, 'Rachel').post('/api/mavae/study', json={
        'action': 'story.start', 'listener': 'Avery', 'args': {'prompt': 'a dragon who is afraid of the dark', 'minutes': 20}})
    assert r.status_code == 200 and r.get_json()['as'] == 'Avery'
    body = sent[0]['json']
    assert sent[0]['url'] == 'https://tv.example/api/hub/mavae/study'
    assert body['member']['kind'] == 'child'
    assert body['member']['email'].endswith('-avery@homehub.invalid')
    assert 'rachel@family.example' in body['admin_emails']
    assert body['args'] == {'prompt': 'a dragon who is afraid of the dark', 'minutes': 20}
    # Writing a story takes the model a while: the Hub must wait for it.
    assert sent[0]['timeout'][1] >= 240


def test_a_child_cannot_act_as_a_grown_up_or_send_unknown_actions(app, sent):
    c = client(app, 'Avery')
    c.post('/api/mavae/study', json={'action': 'library', 'listener': 'Rachel'})
    assert sent[0]['json']['member']['name'] == 'Avery'
    assert sent[0]['json']['member']['kind'] == 'child'
    r = c.post('/api/mavae/study', json={'action': 'admin.delete_everything'})
    assert r.status_code == 400 and len(sent) == 1


def test_course_students_are_named_on_the_page_and_sent_as_study_emails(app, sent):
    client(app, 'Rachel').post('/api/mavae/study', json={
        'action': 'course.create', 'args': {'subject': 'Fractions', 'students': ['Avery', 'Nobody']}})
    students = sent[0]['json']['args']['students']
    assert [s['name'] for s in students] == ['Avery']
    assert students[0]['email'].endswith('-avery@homehub.invalid')
    assert sent[0]['json']['member'] == {'name': 'Rachel', 'email': 'rachel@family.example', 'kind': 'admin'}


def test_books_upload_as_raw_bytes_with_the_member_in_a_header(app, sent):
    r = client(app, 'Rachel').post('/api/mavae/study/upload?name=Moby.epub&audience=adults', data=b'PK\x03\x04book',
                                   content_type='application/epub+zip')
    assert r.status_code == 200
    call = sent[0]
    assert call['url'].endswith('/api/hub/mavae/study/upload') and call['data'] == b'PK\x03\x04book'
    assert call['params'] == {'name': 'Moby.epub', 'audience': 'adults'}
    member = json.loads(base64.b64decode(call['headers']['x-mavae-member']))
    assert member['email'] == 'rachel@family.example' and 'rachel@family.example' in member['admin_emails']


def test_story_lines_are_spoken_in_the_character_voice_only_if_it_looks_like_one(app, sent):
    c = client(app, 'Avery')
    r = c.post('/api/mavae/study/speech', json={'text': 'Hello, moon!', 'voice': 'am_puck', 'mood': 'excited'})
    assert r.status_code == 200 and r.data == b'mp3'
    assert sent[0]['json'] == {'text': 'Hello, moon!', 'voice': 'am_puck', 'mood': 'excited', 'style': 'story'}
    # Stories can take a while to voice with feeling: the Hub waits for it.
    assert sent[0]['timeout'][1] >= 120
    c.post('/api/mavae/study/speech', json={'text': 'Hi', 'voice': '../etc/passwd', 'mood': 'evil'})
    assert sent[1]['json'] == {'text': 'Hi', 'style': 'story'}


def test_kids_corner_lets_grown_ups_pick_the_listener_but_not_kids(app, sent):
    page = client(app, 'Rachel').get('/mavae/stories?start=story').get_data(as_text=True)
    assert 'id="msListener"' in page and '<option value="Avery"' in page and 'data-start="story"' in page
    page = client(app, 'Avery').get('/mavae/stories').get_data(as_text=True)
    assert 'id="msListener"' not in page and 'id="msTell"' in page
    # Mavae's chat opens tabs by path (chat links can't carry a query string).
    assert 'data-start="learn"' in client(app, 'Avery').get('/mavae/stories/learn').get_data(as_text=True)


def test_errors_from_mavae_come_back_readable(app, monkeypatch):
    from app.blueprints import mavae_study
    monkeypatch.setattr(mavae_study, '_bridge', lambda: ('https://tv.example', 'k' * 30))
    monkeypatch.setattr(requests, 'post', lambda *a, **k: Reply({'error': "That book isn't one for kids."}, status=403))
    r = client(app, 'Avery').post('/api/mavae/study', json={'action': 'book.read', 'args': {'bookId': 'b'}})
    assert r.status_code == 403 and r.get_json()['error'] == "That book isn't one for kids."

    def slow(*a, **k):
        raise requests.Timeout()
    monkeypatch.setattr(requests, 'post', slow)
    r = client(app, 'Avery').post('/api/mavae/study', json={'action': 'story.next', 'args': {'storyId': 's'}})
    assert r.status_code == 504
