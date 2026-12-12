"""Mavae in Home Hub: shopping, chores, memos and gold stars, plus star
givers (grandparents and others an admin allows)."""
import random

import pytest

from app import create_app, db
from app.models import FamilyMember, ShoppingList


@pytest.fixture()
def app():
    app = create_app({
        'TESTING': True,
        'SQLALCHEMY_DATABASE_URI': 'sqlite://',
        'SECRET_KEY': 'test',
        'MAVAE_RANDOM': random.Random(7),
        'HOMEHUB_CONFIG': {
            'admin_name': 'Rachel',
            'family_members': ['Rachel', 'Mykal', 'Avery', 'Harley'],
            'feature_toggles': {'reward_system': True},
            'menu_visibility': {'reward_system': True},
        },
    })
    with app.app_context():
        db.create_all()
        for name, role, tier in [
            ('Rachel', 'admin', 'immediate'), ('Mykal', 'admin', 'immediate'),
            ('Avery', 'child', 'immediate'), ('Harley', 'child', 'immediate'),
            ('Grandma Jo', 'standard', 'extended'),
        ]:
            if not FamilyMember.query.filter_by(name=name).first():
                db.session.add(FamilyMember(name=name, role=role, access_tier=tier, pin='1234'))
        for name in ('Groceries', 'Costco'):
            db.session.add(ShoppingList(name=name, creator='Rachel'))
        db.session.commit()
    return app


@pytest.fixture()
def client(app):
    return app.test_client()


def as_member(client, name):
    with client.session_transaction() as session:
        session['current_member'] = name


def chat(client, message, pending=None):
    resp = client.post('/api/mavae/chat', json={'message': message, 'pending': pending})
    assert resp.status_code == 200
    return resp.get_json()


def test_shopping_asks_which_list_then_plans_the_add(client):
    as_member(client, 'Mykal')
    first = chat(client, 'add milk and eggs to the shopping list')
    assert first['do'] is None
    assert first['choices'] == ['Groceries', 'Costco']
    second = chat(client, 'Costco', first['pending'])
    assert second['do']['kind'] == 'shopping.add'
    assert second['do']['items'] == ['Milk', 'Eggs']
    assert second['do']['list_name'] == 'Costco'
    assert 'milk' in second['text'].lower()


def test_named_list_needs_no_question(client):
    as_member(client, 'Rachel')
    assert chat(client, 'add paper towels to groceries')['do']['list_name'] == 'Groceries'
    assert chat(client, 'add chips to the grocery list')['do']['list_name'] == 'Groceries'
    assert chat(client, 'we need diapers from costco')['do']['list_name'] == 'Costco'
    # Not naming a list (or naming one that doesn't exist) still asks.
    assert chat(client, 'add milk to the shopping list')['do'] is None
    unknown = chat(client, 'add milk to the walmart list')
    assert unknown['do'] is None and 'walmart' in unknown['text'].lower()


def test_chore_asks_who_and_supports_up_for_grabs(client):
    as_member(client, 'Rachel')
    ask = chat(client, 'add a chore to vacuum the stairs')
    assert 'Anyone (up for grabs)' in ask['choices']
    plan = chat(client, 'Anyone (up for grabs)', ask['pending'])['do']
    assert plan == {'kind': 'chore.add', 'description': 'Vacuum the stairs', 'task_type': 'chore', 'assignees': [], 'up_for_grabs': True}
    direct = chat(client, 'have Harley feed the dog')['do']
    assert direct['assignees'] == ['Harley']


def test_memo_asks_who_it_is_for(client):
    as_member(client, 'Mykal')
    ask = chat(client, 'post a memo: movie night tonight')
    assert 'The household' in ask['choices']
    plan = chat(client, 'The household', ask['pending'])['do']
    assert plan['visibility'] == 'family'
    assert plan['text'] == 'Movie night tonight'


def test_parents_give_stars_and_kids_still_stick_them(client):
    as_member(client, 'Mykal')
    plan = chat(client, 'give Avery a star for helping with dinner')['do']
    assert plan == {'kind': 'star.give', 'children': ['Avery'], 'note': 'helping with dinner', 'count': 1}
    # The page carries out the plan through the normal endpoint...
    award = client.post('/api/gold-stars/awards', json={'child_name': 'Avery', 'note': 'helping with dinner'}).get_json()
    assert award['ok'] is True
    # ...and Avery sticks it on the chart herself.
    as_member(client, 'Avery')
    stuck = client.post('/api/gold-stars/poster/add', json={'child_name': 'Avery', 'mode': 'stick'}).get_json()
    assert stuck['ok'] is True


def test_kids_are_told_kindly_that_stars_come_from_grown_ups(client):
    as_member(client, 'Avery')
    reply = chat(client, 'give Harley a star')
    assert reply['do'] is None
    assert 'grown-up' in reply['text']


def test_star_givers_need_an_admin_to_allow_them(client):
    as_member(client, 'Grandma Jo')
    assert chat(client, 'give Avery a star')['do'] is None
    assert client.post('/api/gold-stars/awards', json={'child_name': 'Avery'}).status_code in (403, 401)

    # Only admins can grant it.
    with client.application.app_context():
        jo = FamilyMember.query.filter_by(name='Grandma Jo').first().id
    assert client.put(f'/api/family-members/{jo}/star-giver', json={'enabled': True}).status_code in (401, 403)
    as_member(client, 'Rachel')
    granted = client.put(f'/api/family-members/{jo}/star-giver', json={'enabled': True}).get_json()
    assert granted['member']['can_give_stars'] is True
    members = client.get('/api/family-members').get_json()['members']
    assert next(m for m in members if m['name'] == 'Grandma Jo')['can_give_stars'] is True

    as_member(client, 'Grandma Jo')
    summary = client.get('/api/home-screen/summary').get_json()
    assert summary['access']['reward_system'] is True  # sees the star chart on the Home screen
    assert chat(client, 'give Avery a star')['do']['children'] == ['Avery']
    award = client.post('/api/gold-stars/awards', json={'child_name': 'Avery', 'note': 'visiting'}).get_json()
    assert award['ok'] is True
    # She can undo her own star, but not a parent's.
    assert client.post(f"/api/gold-stars/awards/{award['award_id']}/void", json={'reason': 'oops'}).get_json()['ok'] is True
    as_member(client, 'Mykal')
    parents = client.post('/api/gold-stars/awards', json={'child_name': 'Harley'}).get_json()['award_id']
    as_member(client, 'Grandma Jo')
    assert client.post(f'/api/gold-stars/awards/{parents}/void', json={'reason': 'x'}).status_code == 403
    # Her PIN unlocks the star chart on the Home screen.
    poster = client.post('/api/gold-stars/poster/unlock', json={'parent': 'Grandma Jo', 'pin': '1234'}).get_json()
    assert poster['ok'] is True

    as_member(client, 'Rachel')
    client.put(f'/api/family-members/{jo}/star-giver', json={'enabled': False})
    as_member(client, 'Grandma Jo')
    assert chat(client, 'give Avery a star')['do'] is None


def test_extended_family_reach_the_home_screen(client):
    as_member(client, 'Grandma Jo')
    assert client.get('/').status_code == 302
    assert client.get('/home-screen').status_code == 200
    assert b'mavaeFab' in client.get('/home-screen').data


def test_mavae_is_on_the_home_screen_for_signed_in_members(client):
    as_member(client, 'Mykal')
    page = client.get('/home-screen').data
    assert b'id="mavaeFab"' in page
    assert b'js/mavae.js' in page


def test_other_messages_go_to_the_ai_with_household_context(client, monkeypatch):
    import app.blueprints.mavae as mavae

    sent = {}

    class Resp:
        status_code = 200
        content = b'{}'

        def json(self):
            return {'text': 'Long day? I hear you.', 'actions': [], 'intent': {'tool': 'shopping.add', 'items': ['ice cream'], 'list': ''}}

    def fake_post(url, json=None, headers=None, timeout=None):
        sent.update(json)
        return Resp()

    monkeypatch.setenv('MILLITOP_BRIDGE_KEY', 'test-bridge-key-' + 'x' * 32)
    monkeypatch.setattr(mavae.requests, 'post', fake_post)
    as_member(client, 'Rachel')
    reply = chat(client, 'ugh what a day, I could really use some ice cream')
    assert sent['home']['shopping_lists'] == ['Groceries', 'Costco']
    assert sent['home']['can_give_stars'] is True
    assert reply['choices'] == ['Groceries', 'Costco']  # the AI's idea still asks which list


class _FakeMillitop:
    """Stands in for the MILLITOP dashboard's Mavae endpoints."""

    def __init__(self, chat_reply=None, shortcuts=None):
        self.calls = []
        self.chat_reply = chat_reply or {'text': 'Hi!', 'actions': []}
        self.shortcuts = shortcuts or []
        self.home_reply = {'handled': False}

    def __call__(self, url, json=None, headers=None, timeout=None):
        self.calls.append((url, json))
        body = {'shortcuts': self.shortcuts, 'lessons': []} if url.endswith('/api/hub/mavae/lessons') else \
            self.home_reply if url.endswith('/api/hub/home/command') else \
            {'ok': True, 'ticket': 'T1', 'path': '/api/mavae/ears'} if url.endswith('/api/hub/ears/ticket') else \
            {'ok': True, 'person': (json or {}).get('person')} if url.endswith('/api/hub/ears/enroll') else \
            {'ok': True, 'saved': True} if url.endswith('/notice') else self.chat_reply

        class Resp:
            status_code = 200
            content = b'{}'

            def json(self_inner):
                return body
        return Resp()


@pytest.fixture()
def millitop(monkeypatch):
    import app.blueprints.mavae as mavae
    mavae._SHORTCUTS.clear()
    fake = _FakeMillitop()
    monkeypatch.setenv('MILLITOP_BRIDGE_KEY', 'test-bridge-key-' + 'x' * 32)
    monkeypatch.setattr(mavae.requests, 'post', fake)
    return fake


def test_taught_shortcuts_are_used(client, millitop):
    millitop.shortcuts = [{'phrase': 'the big list', 'means': 'Costco'}]
    as_member(client, 'Rachel')
    assert chat(client, 'add eggs to the big list')['do']['list_name'] == 'Costco'


def test_corrections_go_to_mavae_and_get_redone(client, millitop):
    millitop.chat_reply = {'text': 'Ah, Costco! Thanks, Rachel.', 'learned': {'status': 'active'},
                           'redo': 'add eggs to the Costco list', 'undo_last': True, 'actions': []}
    as_member(client, 'Rachel')
    reply = chat(client, 'no, the big list is Costco')
    assert reply['do']['list_name'] == 'Costco'
    assert reply['undo_last'] is True
    assert reply['text'].startswith('Ah, Costco!')
    sent = next(body for url, body in millitop.calls if url.endswith('/api/hub/mavae'))
    assert sent['member']['is_admin'] is True  # Home Hub admins are Mavae's trainers
    assert 'admin_names' in sent


def test_undo_is_reported_as_something_she_noticed(client, millitop):
    as_member(client, 'Rachel')
    resp = client.post('/api/mavae/feedback', json={'kind': 'undo', 'said': 'add paper towels', 'did': 'Added paper towels to Groceries'})
    assert resp.get_json()['saved'] is True
    url, body = millitop.calls[-1]
    assert url.endswith('/api/hub/mavae/notice')
    assert body['said'] == 'add paper towels'
    assert client.post('/api/mavae/feedback', json={'kind': 'other'}).status_code == 400


def _at(client, hour, minute=0):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    now = datetime.now(ZoneInfo('America/New_York')).replace(hour=hour, minute=minute, second=0, microsecond=0)
    client.application.config['MAVAE_NOW'] = now
    return now


def test_bedtime_reader_answer_and_reminder(client):
    _at(client, 19, 52)
    as_member(client, 'Mykal')
    reply = chat(client, 'Who is the bed time reader tonight?')
    # A fresh Home Hub starts the rotation with Rachel today.
    assert 'Rachel' in reply['text']
    assert 'Avery picks the movie' in reply['text']
    assert 'Harley picks the book' in reply['text']
    assert reply['choices'] == ['Yes, remind Avery', 'No thanks']
    plan = chat(client, 'Yes, remind Avery', reply['pending'])['do']
    assert plan['kind'] == 'reminder.add'
    assert plan['start_time'] == '20:15' and plan['end_time'] == '20:30'
    assert plan['for'] == ['Avery', 'Rachel']
    assert plan['reminder_at'].endswith('Z')
    # The page creates it through the calendar like anyone would.
    made = client.post('/api/calendar/events', json={
        'title': plan['title'], 'event_type': 'reminder', 'start_date': plan['date'], 'end_date': plan['date'],
        'start_time': plan['start_time'], 'end_time': plan['end_time'], 'is_all_day': False,
        'visibility': 'restricted', 'invited_members': plan['for'], 'for_members': plan['for'], 'reminder_at': plan['reminder_at'],
    }).get_json()
    assert made['ok'] is True


def test_bedtime_for_the_reader_kids_and_late_at_night(client):
    _at(client, 18)
    as_member(client, 'Rachel')
    mine = chat(client, "who's reading tonight")['text']
    assert "your night to read" in mine or "reader tonight" in mine
    as_member(client, 'Avery')
    kid = chat(client, 'who picks the movie tonight')['text']
    assert 'Mommy' in kid and 'you get to pick the movie' in kid
    _at(client, 22, 15)
    as_member(client, 'Mykal')
    late = chat(client, 'who was the bedtime reader tonight')['text']
    assert 'Tomorrow' in late and 'Mykal' in late
    assert 'your night to read' in chat(client, "who's reading tomorrow")['text']
    as_member(client, 'Grandma Jo')
    assert 'household' in chat(client, 'who is the bedtime reader tonight')['text']


def test_mavae_gets_todays_household_facts(client, millitop):
    _at(client, 17)
    as_member(client, 'Rachel')
    chat(client, 'what should we do this evening?')
    sent = next(body for url, body in millitop.calls if url.endswith('/api/hub/mavae'))
    today = ' '.join(sent['home']['today'])
    assert 'Bedtime is 8:30 PM' in today
    assert 'reads tonight' in today
    assert 'calendar' in today


def test_goodnight_remembers_todays_stars(client):
    _at(client, 20, 25)
    as_member(client, 'Mykal')
    client.post('/api/gold-stars/awards', json={'child_name': 'Avery', 'note': 'helping with dinner'})
    client.post('/api/gold-stars/awards', json={'child_name': 'Harley', 'note': 'kindness'})
    as_member(client, 'Avery')
    night = chat(client, 'goodnight Mavae')['text']
    assert 'helping with dinner' in night and 'Avery' in night
    as_member(client, 'Mykal')
    both = chat(client, 'say goodnight to the girls')['text']
    assert 'Avery' in both and 'Harley' in both and 'kindness' in both
    me = chat(client, "I'm going to bed")['text']
    assert 'Mykal' in me and 'Avery' in me  # the parent hears the girls' star news


def test_kids_can_ask_about_their_stars_and_favorites(client):
    _at(client, 18)
    as_member(client, 'Mykal')
    client.post('/api/gold-stars/awards', json={'child_name': 'Harley', 'note': 'reading'})
    as_member(client, 'Harley')
    reply = chat(client, 'how many stars do I have?')['text']
    assert 'reading' in reply and 'waiting' in reply
    with client.application.app_context():
        row = FamilyMember.query.filter_by(name='Harley').first()
        row.favorite_color = 'purple'
        db.session.commit()
    assert 'purple' in chat(client, "what's my favorite color?")['text']


def test_mavae_knows_who_she_is_talking_to(client, millitop):
    as_member(client, 'Avery')
    chat(client, 'tell me a joke')
    sent = next(body for url, body in millitop.calls if url.endswith('/api/hub/mavae'))
    assert sent['home']['speaker']['kind'] == 'child'


def test_house_controls_go_through_home_assistant_with_a_yes_for_locks(client, millitop):
    as_member(client, 'Avery')
    millitop.home_reply = {'text': 'Done! Kids Room Light is on.'}
    assert chat(client, 'turn on the kids room light')['text'] == 'Done! Kids Room Light is on.'
    sent = [body for url, body in millitop.calls if url.endswith('/api/hub/home/command')][-1]
    assert sent['member']['kind'] == 'child' and sent['confirm'] is False

    as_member(client, 'Rachel')
    millitop.home_reply = {'text': 'Just to be sure: unlock Front Door?', 'confirm': True}
    ask = chat(client, 'unlock the front door')
    assert ask['choices'] == ['Yes', 'No']
    millitop.home_reply = {'text': 'Unlocked Front Door.'}
    assert chat(client, 'Yes', ask['pending'])['text'] == 'Unlocked Front Door.'
    sent = [body for url, body in millitop.calls if url.endswith('/api/hub/home/command')][-1]
    assert sent['confirm'] is True and sent['text'] == 'unlock the front door'
    assert chat(client, 'no', ask['pending'])['text'].startswith('Okay')


def test_ordinary_chat_does_not_touch_the_house(client, millitop):
    as_member(client, 'Rachel')
    chat(client, 'tell me something fun')
    assert not any(url.endswith('/api/hub/home/command') for url, _ in millitop.calls)


def test_voice_house_bridge_http_error_is_not_treated_as_chat(client, millitop, monkeypatch):
    import app.blueprints.mavae as mavae
    original = millitop.__call__

    def post(url, **kwargs):
        if url.endswith('/api/hub/home/command'):
            class Response:
                status_code = 404
            return Response()
        return original(url, **kwargs)

    monkeypatch.setattr(mavae.requests, 'post', post)
    as_member(client, 'Rachel')
    reply = chat(client, 'turn on the kids room light')
    assert 'house bridge' in reply['text']
    assert not any(url.endswith('/api/hub/mavae') for url, _ in millitop.calls)


def test_voice_profiles_page_and_who_may_record(client, millitop):
    as_member(client, 'Rachel')
    page = client.get('/mavae/voice').data.decode()
    assert 'Teach Mavae your voice' in page and 'Avery (kid)' in page  # admins can record for the kids
    ok = client.post('/api/mavae/voice/enroll', json={'person': 'Avery', 'samples': ['AA==', 'AA==', 'AA==']}).get_json()
    assert ok['ok'] is True
    sent = [body for url, body in millitop.calls if url.endswith('/api/hub/ears/enroll')][-1]
    assert sent['person'] == 'Avery' and sent['member']['is_admin'] is True
    as_member(client, 'Avery')
    kid_page = client.get('/mavae/voice').data.decode()
    assert '<option value="Avery"' in kid_page and '<option value="Harley"' not in kid_page  # kids only record themselves
    assert client.post('/api/mavae/voice/enroll', json={'person': 'Harley', 'samples': ['AA=='] * 3}).status_code == 403


def test_listening_ticket_becomes_a_secure_websocket_address(client, millitop):
    as_member(client, 'Mykal')
    data = client.post('/api/mavae/ears/ticket', json={}).get_json()
    assert data['url'] == 'wss://tvadmin.millitop.net/api/mavae/ears?ticket=T1'
    sent = [j for u, j in millitop.calls if u.endswith('/api/hub/ears/ticket')][-1]
    assert sent['voices_only'] is False  # a signed-in page wakes for "Hey Mavae" even if the voice match falls short
    client.post('/api/mavae/ears/ticket', json={'voices_only': True})
    assert [j for u, j in millitop.calls if u.endswith('/api/hub/ears/ticket')][-1]['voices_only'] is True


def test_a_recognized_voice_can_only_make_mavae_more_careful(client, millitop):
    as_member(client, 'Mykal')  # the wall tablet is signed in as a parent
    reply = chat(client, 'give Harley a star')
    assert reply['do'] is not None and reply['as'] == 'Mykal'
    kid = client.post('/api/mavae/chat', json={'message': 'give Harley a star', 'speaker': 'Avery'}).get_json()
    assert kid['do'] is None and 'grown-up' in kid['text']  # Avery spoke, so Avery's rules apply
    as_member(client, 'Avery')
    still_kid = client.post('/api/mavae/chat', json={'message': 'give Harley a star', 'speaker': 'Mykal'}).get_json()
    assert still_kid['do'] is None  # a parent's voice on a kid's screen doesn't unlock parent things


def test_settings_links_to_voice_training(client):
    as_member(client, 'Rachel')
    page = client.get('/settings').data.decode()
    assert 'href="/mavae/voice"' in page and 'Teach Mavae my voice' in page


def test_meeting_follow_ups_become_todos_on_my_own_list(app):
    from app.services import mavae_actions

    with app.test_request_context():   # the planner checks who is signed in, so it needs a request
        plan = mavae_actions.handle_intent({'tool': 'todo.add', 'items': ['order cables', 'Confirm cutover date', '  ']}, 'Mykal')
        assert plan['do']['kind'] == 'todo.add'
        assert plan['do']['items'] == ['Order cables', 'Confirm cutover date']
        assert plan['do']['assignees'] == ['Mykal']
        assert 'order cables' in plan['text'].lower()
        empty = mavae_actions.handle_intent({'tool': 'todo.add', 'items': []}, 'Mykal')
        assert empty['do'] is None


def test_a_place_with_a_day_and_time_goes_on_the_agenda_and_nothing_is_guessed(app):
    from app.services import mavae_actions

    with app.test_request_context():
        plan = mavae_actions.handle_intent({'tool': 'agenda.add', 'entries': [
            {'title': 'Walk the annex', 'place': 'Annex, 12 Main St', 'date': '2026-12-10', 'time': '09:30'},
            {'title': 'Pick up cables', 'place': 'Micro Center', 'date': '', 'time': ''},
        ]}, 'Mykal')
        assert plan['do']['kind'] == 'agenda.add'
        assert plan['do']['member'] == 'Mykal'
        assert len(plan['do']['entries']) == 1
        entry = plan['do']['entries'][0]
        assert entry['location_name'] == 'Walk the annex'
        assert entry['location_address'] == 'Annex, 12 Main St'
        assert (entry['date'], entry['start_time']) == ('2026-12-10', '09:30')
        assert 'family' in plan['text'].lower()
        assert 'pick up cables' in plan['text'].lower()  # held back, and said so

        asked = mavae_actions.handle_intent({'tool': 'agenda.add', 'entries': [{'title': 'Dentist', 'date': '', 'time': ''}]}, 'Mykal')
        assert asked['do'] is None
        assert 'day and' in asked['text'].lower() or 'start time' in asked['text'].lower()

        bad = mavae_actions.handle_intent({'tool': 'agenda.add', 'entries': [
            {'title': 'Visit', 'place': 'Site', 'date': '2026-13-45', 'time': '25:99'}]}, 'Mykal')
        assert bad['do'] is None


def test_the_agenda_creates_the_family_calendar_event_the_plan_relies_on(client):
    """The browser carries the plan out through the normal agenda endpoint; that is what shows it to the family."""
    from app.models import FamilyCalendarEvent

    as_member(client, 'Mykal')
    resp = client.post('/api/daily-agenda/entries', json={
        'member_name': 'Mykal', 'date': '2026-12-10', 'start_time': '09:30', 'end_time': '',
        'location_name': 'Walk the annex', 'location_address': 'Annex, 12 Main St', 'details': ''})
    assert resp.status_code == 201
    with client.application.app_context():
        event = FamilyCalendarEvent.query.filter_by(start_date=__import__('datetime').date(2026, 12, 10)).first()
        assert event is not None
        assert event.visibility == 'family'
        assert 'Walk the annex' in event.title
