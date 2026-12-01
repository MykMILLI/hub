"""Mavae's journal: Home Hub sends successful family actions to MILLITOP
in the background (never secrets, never failed requests)."""
import pytest

from app import create_app, db
from app.models import FamilyMember, ShoppingList
from app.services import mavae_journal


@pytest.fixture()
def app():
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite://',
        'SECRET_KEY': 'test',
        'HOMEHUB_CONFIG': {
            'admin_name': 'Rachel',
            'family_members': ['Rachel', 'Mykal', 'Avery', 'Harley'],
            'feature_toggles': {'reward_system': True},
            'menu_visibility': {'reward_system': True},
        },
    })
    with app.app_context():
        db.create_all()
        for name, role in [('Rachel', 'admin'), ('Mykal', 'admin'), ('Harley', 'child')]:
            if not FamilyMember.query.filter_by(name=name).first():
                db.session.add(FamilyMember(name=name, role=role, access_tier='immediate', pin='1234',
                                            email='rachel@example.com' if name == 'Rachel' else None))
        db.session.add(ShoppingList(name='Groceries', creator='Rachel'))
        db.session.commit()
    mavae_journal._queue.clear()
    mavae_journal._who_cache.update(until=0.0, value=None)
    return app


@pytest.fixture()
def client(app):
    c = app.test_client()
    with c.session_transaction() as session:
        session['current_member'] = 'Rachel'
    return c


def test_build_event_keeps_only_safe_short_facts():
    event = mavae_journal.build_event('POST', '/api/chores/<int:chore_id>/done', {'pin': '1234', 'note': 'x' * 400},
                                      {'chore_id': 7}, 'Harley', via_mavae=True)
    assert event['kind'] == 'chore.done'
    assert event['who'] == 'Harley'
    assert len(event['title']) == 200
    assert event['details'] == {'chore_id': 7, 'via': 'mavae'}
    assert 'pin' not in str(event)
    assert mavae_journal.build_event('POST', '/api/messages/send', {'text': 'hi'}, {}, 'Rachel') is None


def test_successful_actions_are_queued_and_failures_are_not(client, app):
    with app.app_context():
        list_id = ShoppingList.query.filter_by(name='Groceries').first().id
    ok = client.post('/api/shopping/items', json={'item': 'Milk', 'list_id': list_id}, headers={'X-Mavae': '1'})
    assert ok.status_code < 400, ok.get_data(as_text=True)
    client.post('/api/shopping/items', json={})  # refused: nothing queued for it
    queued = [e for e, _ in mavae_journal._queue]
    assert [e['kind'] for e in queued] == ['shopping.add']
    assert queued[0]['who'] == 'Rachel'
    assert queued[0]['title'] == 'Milk'
    assert queued[0]['details'].get('via') == 'mavae'
    hint = mavae_journal._queue[0][1]
    assert 'rachel@example.com' in hint['admin_emails']


class _Reply:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body or {}

    def json(self):
        return self._body


def test_flush_sends_with_the_bridge_key_and_retries_when_offline():
    mavae_journal._queue.clear()
    event = mavae_journal.build_event('POST', '/api/chores', {'title': 'Feed the cat'}, {}, 'Mykal')
    mavae_journal._queue.append((event, {'admin_emails': ['rachel@example.com']}))
    sent = []

    def offline(*_a, **_k):
        raise mavae_journal.requests.ConnectionError('down')
    assert mavae_journal.flush('https://tv.example', 'k' * 40, post=offline) == 0
    assert len(mavae_journal._queue) == 1, 'kept for the next try'

    def online(url, json, headers, timeout):
        sent.append((url, json, headers))
        return _Reply(200, {'saved': len(json['events'])})
    assert mavae_journal.flush('https://tv.example', 'k' * 40, post=online) == 1
    assert sent[0][0] == 'https://tv.example/api/hub/journal'
    assert sent[0][2]['x-hub-key'] == 'k' * 40
    assert sent[0][1]['admin_emails'] == ['rachel@example.com']
    assert sent[0][1]['events'][0]['title'] == 'Feed the cat'
    assert not mavae_journal._queue
    assert mavae_journal.flush('https://tv.example', '', post=online) == 0
