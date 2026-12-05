"""The calendar bridge MILLITOP Drive uses: one person's events by email, and adding a meeting.
It answers before the sign-in gate, so it must refuse anything without the bridge key."""
from datetime import date, timedelta

import pytest

from app import create_app, db
from app.models import FamilyCalendarEvent, FamilyMember

KEY = 'k' * 30


@pytest.fixture()
def app(tmp_path, monkeypatch):
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite://',
        'SECRET_KEY': 'test',
        'UPLOAD_FOLDER': str(tmp_path),
        # Sign-in is required for everything else, like production.
        'HOMEHUB_CONFIG': {'admin_name': 'Rachel', 'family_members': ['Rachel', 'Melody'], 'supabase': {'enabled': True}},
    })
    from app.blueprints import drive_bridge
    monkeypatch.setattr(drive_bridge, '_bridge', lambda: ('https://tv.example', KEY))
    with app.app_context():
        db.create_all()
        db.session.add(FamilyMember(name='Rachel', role='admin', access_tier='immediate', email='rachel@family.example'))
        db.session.add(FamilyMember(name='Melody', role='standard', access_tier='immediate', email='melody@family.example'))
        today = date.today()
        db.session.add(FamilyCalendarEvent(title='Family dinner', event_type='event', color='#3b82f6', start_date=today, end_date=today,
                                           is_all_day=True, visibility='family', created_by='Rachel', invited_members_json='[]', for_members_json='[]'))
        db.session.add(FamilyCalendarEvent(title="Melody's private", event_type='event', color='#3b82f6', start_date=today, end_date=today,
                                           is_all_day=True, visibility='private', created_by='Melody', invited_members_json='[]', for_members_json='[]'))
        db.session.commit()
    return app


def post(app, path, body, key=KEY):
    return app.test_client().post(path, json=body, headers={'x-hub-key': key} if key else {})


def window():
    return {'start': date.today().isoformat(), 'end': (date.today() + timedelta(days=3)).isoformat()}


def test_the_bridge_needs_the_key(app):
    for key in ('', 'wrong', None):
        assert post(app, '/api/bridge/calendar/events', {'email': 'rachel@family.example', **window()}, key=key).status_code == 401
    assert app.test_client().get('/api/bridge/calendar/events', headers={'x-hub-key': KEY}).status_code == 405


def test_a_person_sees_what_their_hub_calendar_shows_them(app):
    r = post(app, '/api/bridge/calendar/events', {'email': 'Rachel@Family.example', **window()}).get_json()
    titles = [e['title'] for e in r['events']]
    assert r['found'] and r['member'] == 'Rachel'
    assert 'Family dinner' in titles and "Melody's private" not in titles, 'private events stay private'
    assert post(app, '/api/bridge/calendar/events', {'email': 'nobody@example.com', **window()}).get_json() == {'ok': True, 'found': False, 'events': []}


def test_a_scheduled_meeting_lands_on_the_hosts_calendar_and_invited_members_see_it(app):
    r = post(app, '/api/bridge/calendar/create', {
        'email': 'rachel@family.example', 'title': 'Planning call', 'start_date': date.today().isoformat(), 'start_time': '14:30',
        'end_time': '15:30', 'link': 'https://files.example/meetings', 'invitees': ['melody@family.example', 'stranger@x.com']})
    assert r.get_json()['found'] is True
    melody = post(app, '/api/bridge/calendar/events', {'email': 'melody@family.example', **window()}).get_json()['events']
    mine = [e for e in melody if e['title'] == 'Planning call']
    assert mine and mine[0]['start_time'] == '14:30' and 'files.example/meetings' in mine[0]['description_html']
    assert post(app, '/api/bridge/calendar/create', {'email': 'nobody@example.com', 'title': 'x', 'start_date': date.today().isoformat()}).get_json()['found'] is False
