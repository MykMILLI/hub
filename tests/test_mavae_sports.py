"""Mavae answers sports questions from the live scoreboard, not from guesses."""
from datetime import datetime, timedelta, timezone

import pytest

from app import create_app, db
from app.services import mavae_sports

TEAMS = [('nba', {'id': '5', 'name': 'Cleveland Cavaliers'}), ('nfl', {'id': '5', 'name': 'Cleveland Browns'}),
         ('nba', {'id': '20', 'name': 'Philadelphia 76ers'})]


@pytest.fixture()
def app():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test',
                      'HOMEHUB_CONFIG': {'admin_name': 'Mykal', 'family_members': ['Mykal']}})
    with app.app_context():
        db.create_all()
    return app


def test_team_names_nicknames_and_mishearings():
    def names(message):
        return [t['name'] for _, t in mavae_sports.teams_in(message, TEAMS)]
    assert names('Do the calves play tonight?') == ['Cleveland Cavaliers']   # speech recognition's "calves"
    assert names('did the cavs win') == ['Cleveland Cavaliers']
    assert names('how did the Browns do') == ['Cleveland Browns']
    assert names('are the sixers on tv') == ['Philadelphia 76ers']
    assert names('what is for dinner') == []


def test_facts_give_the_next_and_last_game(app, monkeypatch):
    soon = (datetime.now(timezone.utc) + timedelta(hours=3)).strftime('%Y-%m-%dT%H:%MZ')
    before = (datetime.now(timezone.utc) - timedelta(days=2)).strftime('%Y-%m-%dT%H:%MZ')

    def side(name, home, score='', win=False):
        return {'id': name, 'name': name, 'home': home, 'score': score, 'winner': win}
    games = [{'state': 'pre', 'start': soon, 'tv': ['FanDuel SN'], 'teams': [side('Bulls', False), side('Cavaliers', True)]},
             {'state': 'post', 'start': before, 'tv': [], 'teams': [side('Cavaliers', False, '112', True), side('Knicks', True, '104')]}]
    monkeypatch.setattr(mavae_sports, '_teams', lambda: TEAMS)
    monkeypatch.setattr(mavae_sports.sports, 'team_schedule', lambda league, team_id: games)
    with app.app_context():
        facts = mavae_sports.facts_for('Do the calves play tonight?', 'Mykal', zone=timezone.utc)
        assert mavae_sports.facts_for('add milk to the list', 'Mykal', zone=timezone.utc) == []
    text = ' '.join(facts)
    assert facts[0].startswith('Live sports from Home Hub')
    assert 'next game: Bulls at Cavaliers' in text and 'FanDuel SN' in text
    assert 'last game: Final' in text and 'Cavaliers won' in text
