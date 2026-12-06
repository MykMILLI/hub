from datetime import date, datetime
import requests
from app.services import wger_client as wc

class R:
    def __init__(self, code, body): self.status_code, self._b, self.text = code, body, str(body)
    @property
    def ok(self): return self.status_code < 400
    def json(self): return self._b

def test_check_reports_a_wrong_key(monkeypatch):
    monkeypatch.setattr(requests, 'get', lambda *a, **k: R(403, {}))
    assert 'API key is wrong' in wc.check('http://w:8000', 'bad')['error']
    assert wc.check('nope', 'k')['ok'] is False

def test_search_uses_wger_then_falls_back(monkeypatch):
    monkeypatch.setattr(requests, 'get', lambda *a, **k: R(200, {'suggestions': [{'value': 'Squats', 'data': {'id': 7, 'base_id': 9, 'name': 'Squats', 'category': 'Legs'}}]}))
    assert wc.search_exercises('squat', 'http://w:8000', 'k')[0] == {'id': 9, 'name': 'Squats', 'category': 'Legs', 'muscles': '', 'image': ''}
    def boom(*a, **k): raise requests.ConnectionError()
    monkeypatch.setattr(requests, 'get', boom)
    names = [x['name'] for x in wc.search_exercises('goblet', 'http://down:8000', 'k')]
    assert names == ['Goblet squat']

def test_push_workout_sends_session_and_logs(monkeypatch):
    sent = []
    def post(url, json=None, headers=None, timeout=None):
        sent.append((url.rsplit('/api/v2/', 1)[1], json, headers['Authorization']))
        return R(201, {'id': 42})
    monkeypatch.setattr(requests, 'post', post)
    sid = wc.push_workout('http://w:8000/', 'abc', started=datetime(2026, 12, 5, 6, 0), minutes=45, notes='Legs', rpe=7,
                          sets=[{'wger_id': 9, 'reps': 10, 'weight_kg': 20}, {'wger_id': None, 'reps': 10}])
    assert sid == 42
    assert sent[0][0] == 'workoutsession/' and sent[0][1]['time_end'] == '06:45' and sent[0][2] == 'Token abc'
    assert sent[1][0] == 'workoutlog/' and sent[1][1]['exercise'] == 9 and sent[1][1]['session'] == 42
    assert len(sent) == 2

def test_pull_weights(monkeypatch):
    monkeypatch.setattr(requests, 'get', lambda *a, **k: R(200, {'results': [{'date': '2026-12-01', 'weight': '98.5'}]}))
    assert wc.pull_weights('http://w:8000', 'k') == [(date(2026, 12, 1), 98.5)]


def test_register_user(monkeypatch):
    calls = []
    def post(url, json=None, headers=None, timeout=None):
        calls.append(url)
        if url.endswith('/register/'):
            return R(201, {'message': 'ok'})          # no token in this version
        return R(200, {'token': 'from-login'})
    monkeypatch.setattr(requests, 'post', post)
    r = wc.register_user('http://w:8000', 'adm', 'avery', 'a@x', 'pw')
    assert r == {'ok': True, 'token': 'from-login', 'error': ''} and calls[-1].endswith('/api/v2/login/')
    monkeypatch.setattr(requests, 'post', lambda *a, **k: R(400, {'username': ['A user with that username already exists.']}))
    assert wc.register_user('http://w:8000', 'adm', 'avery', 'a@x', 'pw')['taken'] is True
    monkeypatch.setattr(requests, 'post', lambda *a, **k: R(403, {}))
    assert 'setup-wger-family' in wc.register_user('http://w:8000', 'adm', 'avery', 'a@x', 'pw')['error']
