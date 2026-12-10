import re
from datetime import datetime

from flask import current_app, jsonify, request, session
from sqlalchemy import func

from . import main_bp
from ..models import FamilyMember, db
from ..permissions import is_admin_name
from ..security import sanitize_text
from ..services.supabase_service import supabase_service


def _supabase_auth_enabled() -> bool:
    cfg = current_app.config.get('HOMEHUB_CONFIG', {})
    supa = cfg.get('supabase') if isinstance(cfg, dict) else {}
    if not isinstance(supa, dict):
        return False
    return bool(supa.get('auth_enabled', False))


def _session_has_member() -> bool:
    return bool((session.get('current_member') or '').strip())


def _current_account_payload() -> dict:
    account = session.get('supabase_account') or {}
    if not isinstance(account, dict):
        account = {}
    return {
        'member_name': session.get('current_member') or '',
        'account': {
            'id': account.get('id') or session.get('supabase_user_id') or '',
            'email': account.get('email') or session.get('supabase_email') or '',
            'display_name': account.get('display_name') or (session.get('current_member') or ''),
            'role': account.get('role') or session.get('supabase_role') or 'standard',
            'homehub_access': bool(account.get('homehub_access', False)),
            'homehub_member_name': account.get('homehub_member_name') or '',
        },
        'authenticated': bool(session.get('supabase_user_id') or session.get('supabase_user')),
    }


def _normalize_member_role(value: str | None) -> str:
    role = sanitize_text((value or 'standard').strip().lower())
    return role if role in {'admin', 'child'} else 'standard'


def _find_member_by_email(email: str) -> FamilyMember | None:
    clean_email = sanitize_text((email or '').strip().lower())
    if not clean_email:
        return None
    return FamilyMember.query.filter(func.lower(FamilyMember.email) == clean_email).first()


def _find_member_by_name(name: str) -> FamilyMember | None:
    clean_name = sanitize_text((name or '').strip())
    if not clean_name:
        return None
    return FamilyMember.query.filter(func.lower(FamilyMember.name) == clean_name.lower()).first()


def _suggest_member_name_from_email(email: str) -> str:
    clean_email = sanitize_text((email or '').strip().lower())
    if not clean_email or '@' not in clean_email:
        return ''
    local = clean_email.split('@', 1)[0]
    token = re.split(r'[._\-]+', local)[0].strip()
    if not token:
        token = local.strip()
    if not token:
        return ''
    return token[:1].upper() + token[1:]


def _make_unique_member_name(base_name: str) -> str:
    seed = sanitize_text((base_name or '').strip()) or 'HomeHub User'
    candidate = seed
    suffix = 2
    while _find_member_by_name(candidate):
        candidate = f"{seed} {suffix}"
        suffix += 1
    return candidate


def _resolve_or_create_member_from_supabase(account: dict) -> tuple[FamilyMember | None, str | None]:
    email = sanitize_text(str(account.get('email') or '')).strip().lower()
    display_name = sanitize_text(str(account.get('display_name') or '')).strip()
    mapped_name = sanitize_text(str(account.get('homehub_member_name') or '')).strip()
    role = _normalize_member_role(str(account.get('role') or 'standard'))
    has_homehub_access = bool(account.get('homehub_access'))

    member = _find_member_by_email(email)
    if not member and mapped_name:
        member = _find_member_by_name(mapped_name)
    if not member and display_name:
        member = _find_member_by_name(display_name)
    if not member and email:
        member = _find_member_by_name(_suggest_member_name_from_email(email))

    if member:
        changed = False
        if email and (not member.email or member.email.strip().lower() != email):
            member.email = email
            changed = True
        if role == 'admin' and _normalize_member_role(member.role) != 'admin':
            member.role = 'admin'
            changed = True
        if changed:
            db.session.add(member)
            db.session.commit()
        return member, None

    if not has_homehub_access:
        return None, 'Supabase account is not granted HomeHub access.'

    seed_name = mapped_name or display_name or _suggest_member_name_from_email(email)
    member_name = _make_unique_member_name(seed_name)
    member = FamilyMember(
        name=member_name,
        email=email or None,
        role=role,
    )
    db.session.add(member)
    db.session.commit()
    return member, None


def _start_member_session(login: dict, email: str) -> tuple[dict | None, str | None]:
    """Signs the Supabase user from [login] into Home Hub as their family
    member (password sign-in and one-time links from MILLITOP TV)."""
    account = supabase_service.account_from_user(login.get('user') or {}, fallback_email=email)
    member, member_error = _resolve_or_create_member_from_supabase(account)
    if not member:
        return None, member_error or 'Unable to map Supabase user to HomeHub member'

    member_name = sanitize_text((member.name or '').strip()) or (account.get('display_name') or account.get('email') or 'HomeHub User')
    member_role = _normalize_member_role(member.role)
    account['display_name'] = member_name
    account['homehub_member_name'] = member_name
    account['homehub_access'] = True
    account['role'] = member_role

    previous_seen = getattr(member, 'last_hub_seen_at', None)
    member.last_hub_login_at = datetime.utcnow()
    db.session.add(member)
    db.session.commit()

    supabase_sync = None
    if account.get('email'):
        supabase_sync = supabase_service.provision_or_update_member_user(
            email=str(account.get('email') or ''),
            member_name=member_name,
            role=member_role,
            actor=member_name,
        )

    session['authed'] = True
    session['current_member'] = member_name
    session['supabase_account'] = account
    session['supabase_user'] = login.get('user') or {}
    session['supabase_user_id'] = account.get('id') or ''
    session['supabase_email'] = account.get('email') or ''
    session['supabase_role'] = member_role
    session['supabase_access_token'] = login.get('access_token') or ''
    session['supabase_refresh_token'] = login.get('refresh_token') or ''
    session['show_welcome_modal'] = True
    session['welcome_last_seen_at'] = previous_seen.isoformat() if previous_seen else ''
    session.permanent = True

    return {'supabase_sync': supabase_sync}, None


@main_bp.route('/api/supabase/client-config', methods=['GET'])
def api_supabase_client_config():
    data = supabase_service.client_config()
    return jsonify({'ok': True, **data})


@main_bp.route('/api/supabase/auth/login', methods=['POST'])
def api_supabase_auth_login():
    if not _supabase_auth_enabled():
        return jsonify({'ok': False, 'error': 'Supabase auth is disabled'}), 403

    data = request.get_json(silent=True) or {}
    email = str(data.get('email') or data.get('username') or '').strip()
    password = str(data.get('password') or '')
    if email and '@' not in email:
        by_name = _find_member_by_name(email)
        if by_name and by_name.email:
            email = by_name.email.strip()
        else:
            return jsonify({'ok': False, 'error': 'Invalid username or password'}), 401
    login = supabase_service.auth_password_login(email=email, password=password)
    if not login.get('ok'):
        return jsonify({'ok': False, 'error': login.get('error') or 'Authentication failed'}), 401

    started, start_error = _start_member_session(login, email)
    if not started:
        return jsonify({'ok': False, 'error': start_error}), 403
    supabase_sync = started.get('supabase_sync')
    return jsonify({'ok': True, **_current_account_payload(), 'supabase_sync': supabase_sync})


_FORGOT_SEEN: dict = {}


@main_bp.route('/api/supabase/auth/forgot-password', methods=['POST'])
def api_supabase_auth_forgot_password():
    """Forgot password: one reset for every connected app.

    The family's apps (MILLITOP TV, Mavae, Home Hub, Drive) all sign in with the same
    account, so the reset is done in one place: MILLITOP emails a link, and the new
    password it saves works everywhere. This route only hands the email over, and always
    answers the same way so it never reveals which emails have an account."""
    import time
    import requests
    from .mavae import _bridge
    generic = {'ok': True, 'message': 'If that email has an account, a reset link is on its way. Check your inbox.'}
    data = request.get_json(silent=True) or {}
    email = str(data.get('email') or '').strip()
    if email and '@' not in email:
        by_name = _find_member_by_name(email)
        email = (by_name.email or '').strip() if by_name and by_name.email else ''
    if not email or len(email) > 254 or '@' not in email:
        return jsonify({'ok': False, 'error': 'Enter the email you sign in with.'}), 400
    # Gentle limit: one request per address (and per visitor) every 30 seconds.
    now = time.time()
    for key in (email.lower(), request.remote_addr or ''):
        if now - _FORGOT_SEEN.get(key, 0) < 30:
            return jsonify(generic)
        _FORGOT_SEEN[key] = now
    if len(_FORGOT_SEEN) > 2000:
        _FORGOT_SEEN.clear()
    url, _key = _bridge()
    try:
        requests.post(f"{url}/api/account/password-reset", json={'email': email}, timeout=15,
                      headers={'User-Agent': 'HomeHub-Reset/1'})
    except requests.RequestException:
        current_app.logger.warning('Password reset could not reach MILLITOP.')
    return jsonify(generic)


@main_bp.route('/api/supabase/auth/me', methods=['GET'])
def api_supabase_auth_me():
    payload = _current_account_payload()
    if not payload.get('authenticated'):
        return jsonify({'ok': False, 'error': 'Not authenticated'}), 401
    return jsonify({'ok': True, **payload})


@main_bp.route('/api/supabase/auth/logout', methods=['POST'])
def api_supabase_auth_logout():
    session.pop('authed', None)
    session.pop('current_member', None)
    session.pop('supabase_account', None)
    session.pop('supabase_user', None)
    session.pop('supabase_user_id', None)
    session.pop('supabase_email', None)
    session.pop('supabase_role', None)
    session.pop('supabase_access_token', None)
    session.pop('supabase_refresh_token', None)
    session.pop('show_welcome_modal', None)
    session.pop('welcome_last_seen_at', None)
    return jsonify({'ok': True})


@main_bp.route('/api/supabase/status', methods=['GET'])
def api_supabase_status():
    if not _session_has_member():
        return jsonify({'ok': False, 'error': 'Authentication required'}), 401
    return jsonify({'ok': True, **supabase_service.status()})


@main_bp.route('/api/supabase/probe', methods=['GET'])
def api_supabase_probe():
    member_name = session.get('current_member')
    if not member_name:
        return jsonify({'ok': False, 'error': 'Authentication required'}), 401
    if not is_admin_name(member_name):
        return jsonify({'ok': False, 'error': 'Admin access required'}), 403
    return jsonify(supabase_service.probe())


# ---- MILLITOP TV <-> Home Hub ---------------------------------------------
# Both apps share Supabase accounts. MILLITOP TV's "Go to Home Hub" opens
# /auth/handoff#token_hash=...; Home Hub's "Open MILLITOP TV" goes through
# /go/millitop, which sends a one-time token the other way.

def _millitop_app_url() -> str:
    import os
    cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
    millitop = cfg.get('millitop') if isinstance(cfg.get('millitop'), dict) else {}
    return str(os.environ.get('MILLITOP_APP_URL') or millitop.get('app_url') or 'https://tvadmin.millitop.net/app/').strip()


def _safe_next(value: str) -> str:
    path = str(value or '/').strip()
    return path if re.match(r'^/[A-Za-z0-9/_-]{0,80}$', path) and not path.startswith('//') else '/'


@main_bp.route('/auth/handoff', methods=['GET'])
def auth_handoff_page():
    from flask import render_template
    return render_template('auth_handoff.html', hide_user_ui=True)


@main_bp.route('/api/supabase/auth/handoff', methods=['POST'])
def api_supabase_auth_handoff():
    if not _supabase_auth_enabled():
        return jsonify({'ok': False, 'error': 'Sign-in from MILLITOP TV needs Supabase sign-in turned on in Home Hub.'}), 403
    data = request.get_json(silent=True) or {}
    login = supabase_service.verify_token_hash(str(data.get('token_hash') or ''))
    if not login.get('ok'):
        return jsonify({'ok': False, 'error': login.get('error') or 'That sign-in link has expired.'}), 401
    user = login.get('user') or {}
    started, start_error = _start_member_session(login, str(user.get('email') or ''))
    if not started:
        return jsonify({'ok': False, 'error': start_error}), 403
    return jsonify({'ok': True, 'next': _safe_next(data.get('next')), **_current_account_payload()})


@main_bp.route('/go/millitop', methods=['GET'])
def go_millitop():
    """Opens MILLITOP TV signed in as the same person when possible."""
    from flask import redirect
    from urllib.parse import urlencode
    app_url = _millitop_app_url()
    # Optional: open Live TV, on a channel (Mavae's "your morning channel"). Channel ids look like tvg:abc or name:abc.
    extra = {}
    channel = str(request.args.get('channel') or '').strip()
    if request.args.get('open') == 'livetv' or channel:
        extra['open'] = 'livetv'
    if channel and re.match(r'^(?:tvg|name):[^\x00-\x1f]{1,150}$', channel):
        extra['channel'] = channel
    if extra:
        base = app_url.split('#', 1)[0]
        app_url = f"{base}{'&' if '?' in base else '?'}{urlencode(extra)}"
    email = str(session.get('supabase_email') or '').strip()
    token = supabase_service.one_time_sign_in_hash(email) if email else None
    if not token:
        # Say why in the log, so "I had to sign in again" can be traced.
        if not email:
            reason = 'this session has no sign-in email (signed in with a PIN, not email and password)'
        elif not supabase_service._admin_ready():
            reason = "Home Hub has no Supabase service role key, so it can't make one-time sign-in links"
        else:
            reason = f'Supabase would not make a sign-in link for {email}'
        current_app.logger.warning('Open MILLITOP TV: not signed in automatically: %s', reason)
        return redirect(app_url)
    current_app.logger.info('Open MILLITOP TV: one-time sign-in link made for %s', email)
    # Query, not #: the web app uses the # part for its own pages. The token
    # works once and expires; the app removes it from the address at once.
    base = app_url.split('#', 1)[0]
    joiner = '&' if '?' in base else '?'
    return redirect(f"{base}{joiner}sso={token}")


def _drive_app_url() -> str:
    import os
    cfg = current_app.config.get('HOMEHUB_CONFIG', {}) or {}
    drive = cfg.get('drive') if isinstance(cfg.get('drive'), dict) else {}
    return str(os.environ.get('DRIVE_APP_URL') or drive.get('app_url') or 'https://files.millitop.net').strip().rstrip('/')


@main_bp.route('/go/drive', methods=['GET'])
def go_drive():
    """Opens Drive signed in as the same person (single sign-on through Supabase).

    ?to=/meetings opens a page inside Drive. Drive redeems the one-time token
    at /login?sso=..., which works once and expires.
    """
    from flask import redirect
    from urllib.parse import urlencode
    app_url = _drive_app_url()
    target = _safe_next(request.args.get('to') or '/')
    email = str(session.get('supabase_email') or '').strip()
    token = supabase_service.one_time_sign_in_hash(email) if email else None
    if not token:
        if not email:
            reason = 'this session has no sign-in email (signed in with a PIN, not email and password)'
        elif not supabase_service._admin_ready():
            reason = "Home Hub has no Supabase service role key, so it can't make one-time sign-in links"
        else:
            reason = f'Supabase would not make a sign-in link for {email}'
        current_app.logger.warning('Open Drive: not signed in automatically: %s', reason)
        return redirect(f"{app_url}/login?{urlencode({'redirect': target})}")
    current_app.logger.info('Open Drive: one-time sign-in link made for %s', email)
    return redirect(f"{app_url}/login?{urlencode({'sso': token, 'redirect': target})}")
