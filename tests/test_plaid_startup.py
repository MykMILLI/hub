"""Home Hub must start even when the plaid-python library can't be loaded (Dec 8, 2026 outage)."""
from app import create_app, plaid_service


def test_home_hub_starts_when_plaid_wont_load(monkeypatch):
    monkeypatch.setattr(plaid_service, 'PLAID_AVAILABLE', False)
    monkeypatch.setattr(plaid_service, 'PLAID_IMPORT_ERROR', 'ImportError: cannot import name Configuration')
    monkeypatch.setenv('PLAID_CLIENT_ID', 'id-for-test')
    monkeypatch.setenv('PLAID_SECRET', 'secret-for-test')
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test'})
    assert app is not None


def test_plaid_is_switched_off():
    app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test'})
    with app.app_context():
        assert plaid_service.plaid_service.is_configured() is False
    assert 'plaid' not in open('requirements.txt').read().lower()
