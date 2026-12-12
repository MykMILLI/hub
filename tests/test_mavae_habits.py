"""Mavae learns routines from what each person asks, offers them at the right time, and forgets on request."""
from datetime import datetime, timedelta, timezone

import pytest

from app import create_app, db
from app.models import MavaeConversation, MavaeHabit, MavaeTurn
from app.services import mavae_habits

UTC = timezone.utc


@pytest.fixture()
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test',
                      'HOMEHUB_CONFIG': {'admin_name': 'Mykal', 'family_members': ['Mykal', 'Rachel'], 'timezone': 'UTC'}})
    with app.app_context():
        db.create_all()
    return app


def say(member, text, at):
    convo = MavaeConversation(member_name=member, title='t')
    db.session.add(convo)
    db.session.flush()
    db.session.add(MavaeTurn(conversation_id=convo.id, role='user', text=text, speaker=member, created_at=at))
    db.session.commit()


def weekday_mornings(start, count):
    day, out = start, []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.replace(hour=7, minute=25 + len(out) * 3))
        day += timedelta(days=1)
    return out


def test_a_routine_is_learned_and_offered_near_its_time_once_a_day(app):
    now = datetime(2026, 12, 10, 7, 30, tzinfo=UTC)          # a Thursday
    with app.app_context():
        for at in weekday_mornings(datetime(2026, 11, 30), 4):
            say('Mykal', "what's the weather like today", at.replace(tzinfo=None))
        say('Mykal', 'tell me a joke', datetime(2026, 12, 1, 7, 30))
        say('Rachel', "what's the weather", datetime(2026, 12, 1, 7, 30))   # only once: not a routine
        habits = mavae_habits.refresh('Mykal', UTC, now)
        assert [(h.topic, h.days) for h in habits] == [('weather', 'weekdays')]
        assert mavae_habits.refresh('Rachel', UTC, now) == []
        offer = mavae_habits.offer('Mykal', UTC, now=now)
        assert offer and offer['ask'] == "What's the weather today?" and 'like most mornings' in offer['text']
        assert mavae_habits.offer('Mykal', UTC, now=now) is None                      # once a day
        assert mavae_habits.offer('Mykal', UTC, now=now + timedelta(days=1, hours=5)) is None   # not at lunchtime


def test_kids_only_get_kid_routines(app):
    now = datetime(2026, 12, 10, 7, 30, tzinfo=UTC)
    with app.app_context():
        for at in weekday_mornings(datetime(2026, 11, 30), 4):
            say('Avery', 'what is in the news', at.replace(tzinfo=None))
        assert mavae_habits.offer('Avery', UTC, is_child=True, now=now) is None


def test_forgetting_is_for_good_and_shows_in_the_api(app):
    now = datetime.now(UTC)
    with app.app_context():
        for i in range(4):
            say('Mykal', 'tell me a bedtime story', (now - timedelta(days=i + 1)).replace(tzinfo=None))
    c = app.test_client()
    with c.session_transaction() as s:
        s['current_member'] = 'Mykal'
    listed = c.get('/api/mavae/habits').get_json()['habits']
    assert [h['topic'] for h in listed] == ['story'] and listed[0]['ask'] == 'Tell me a bedtime story'
    assert c.post(f"/api/mavae/habits/{listed[0]['id']}/forget").get_json()['forgot'] == 1
    assert c.get('/api/mavae/habits').get_json()['habits'] == []            # and it isn't learned again
    with app.app_context():
        assert MavaeHabit.query.filter_by(member_name='Mykal', forgotten=True).count() == 1
    assert c.get('/api/mavae/habits/offer').status_code == 200
    assert app.test_client().get('/api/mavae/habits').status_code == 401
