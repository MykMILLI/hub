"""Mavae for Android: download the app from the Hub, and the phone actions Mavae can
take on the phone she's installed on (alarms, timers, calls, texts, maps, apps, torch,
volume, music, Do Not Disturb, calendar).

The app itself is a Flutter shell (MILLITOP repo, `mavae_health/`): the Mavae app page in
a WebView plus a bridge to native Android. When a message comes from that app
(surface "android"), Hub answers phone commands itself (fast, no model) with a
`{"do": {"kind": "phone", ...}}` plan, and the app carries it out on the phone.
"""
from __future__ import annotations

import io
import os
from datetime import datetime

from flask import current_app, jsonify, request, send_file, session

from . import main_bp
from ..security import sanitize_text

APK_NAME = 'mavae-android.apk'
MAX_APK = 200 * 1024 * 1024


def _apk_dir() -> str:
    base = current_app.config.get('UPLOAD_FOLDER') or os.path.join(current_app.root_path, '..', 'uploads')
    path = os.path.join(base, 'apps')
    os.makedirs(path, exist_ok=True)
    return path


def _apk_info() -> dict:
    path = os.path.join(_apk_dir(), APK_NAME)
    if not os.path.exists(path):
        return {'available': False}
    st = os.stat(path)
    return {'available': True, 'size_mb': round(st.st_size / 1048576, 1),
            'uploaded_at': datetime.utcfromtimestamp(st.st_mtime).isoformat() + 'Z', 'url': '/download/mavae-android'}


def _member() -> str:
    return sanitize_text(session.get('current_member') or '').strip()


@main_bp.route('/api/mavae/android', methods=['GET'])
def api_mavae_android_info():
    if not _member():
        return jsonify({'ok': False, 'error': 'Please sign in'}), 401
    from ..permissions import is_admin_name
    return jsonify({'ok': True, 'can_upload': is_admin_name(_member()), **_apk_info()})


@main_bp.route('/api/mavae/android', methods=['POST'])
def api_mavae_android_upload():
    """An admin uploads the APK that tools/build-mavae-health.ps1 built (no redeploy needed)."""
    from ..permissions import is_admin_name
    if not is_admin_name(_member()):
        return jsonify({'ok': False, 'error': 'Only an admin can upload the app.'}), 403
    f = request.files.get('apk')
    if not f or not (f.filename or '').lower().endswith('.apk'):
        return jsonify({'ok': False, 'error': 'Choose the .apk file (it is on your Desktop as MavaeHealth.apk).'}), 400
    head = f.stream.read(4)
    f.stream.seek(0)
    if head != b'PK\x03\x04':
        return jsonify({'ok': False, 'error': "That file isn't an Android app."}), 400
    tmp = os.path.join(_apk_dir(), APK_NAME + '.part')
    f.save(tmp)
    if os.path.getsize(tmp) > MAX_APK:
        os.remove(tmp)
        return jsonify({'ok': False, 'error': 'That file is too big.'}), 400
    os.replace(tmp, os.path.join(_apk_dir(), APK_NAME))
    return jsonify({'ok': True, **_apk_info()})


@main_bp.route('/download/mavae-android', methods=['GET'])
def download_mavae_android():
    path = os.path.join(_apk_dir(), APK_NAME)
    if not _member():
        return ('Please sign in to Home Hub first, then open this link again.', 401)
    if not os.path.exists(path):
        return ('The Mavae Android app has not been uploaded yet. An admin uploads it on the Fitness page (⚙️ Connect).', 404)
    return send_file(path, mimetype='application/vnd.android.package-archive', as_attachment=True, download_name='Mavae.apk',
                     max_age=0)


@main_bp.route('/download/mavae-android/qr.png', methods=['GET'])
def download_mavae_android_qr():
    import qrcode
    img = qrcode.make(request.host_url.rstrip('/') + '/download/mavae-android', box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    buf.seek(0)
    return send_file(buf, mimetype='image/png', max_age=300)
