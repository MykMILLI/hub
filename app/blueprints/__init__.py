from flask import Blueprint, current_app, Response
import json
import os
import subprocess
from datetime import datetime, timezone

# Single app-wide blueprint to preserve all existing URL paths and endpoint names
main_bp = Blueprint('main', __name__)

# Default SW cache version; can be overridden by env SW_CACHE_VERSION or git tag
DEFAULT_SW_CACHE_VERSION = "1"
_STARTED = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")


@main_bp.route('/healthz')
def healthz():
  payload = {
    'ok': True,
    'service': 'homehub',
    'timestamp': datetime.now(timezone.utc).isoformat(),
  }
  return Response(json.dumps(payload), mimetype='application/json')


@main_bp.route('/manifest.webmanifest')
def manifest_webmanifest():
    cfg = current_app.config.get('HOMEHUB_CONFIG', {})
    theme = cfg.get('theme', {})
    name = cfg.get('instance_name', 'HomeHub')
    short_name = (name[:12] + '…') if len(name) > 13 else name
    manifest = {
        "name": name,
        "short_name": short_name,
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "background_color": theme.get('background_color', '#ffffff'),
        "theme_color": theme.get('primary_color', '#2563eb'),
        "icons": [
            {"src": "/static/icons/icon-192.png", "type": "image/png", "sizes": "192x192", "purpose": "any"},
            {"src": "/static/icons/icon-512.png", "type": "image/png", "sizes": "512x512", "purpose": "any"},
            {"src": "/static/icons/homehub.svg", "type": "image/svg+xml", "sizes": "any", "purpose": "any"}
        ]
    }
    return Response(json.dumps(manifest), mimetype='application/manifest+json')


@main_bp.route('/sw.js')
def service_worker():
    try:
        # Offline-first SW with runtime caching and navigation fallback
        # Determine cache version: ENV first, then git tag, then constant
        version = os.environ.get('SW_CACHE_VERSION')
        if not version:
            try:
                repo_root = os.path.abspath(os.path.join(current_app.root_path, '..'))
                res = subprocess.run(
                    ['git', 'describe', '--tags', '--always'],
                    cwd=repo_root,
                    capture_output=True,
                    text=True,
                    timeout=1.5
                )
                if res.returncode == 0:
                    version = (res.stdout or '').strip()
                    if version.startswith('v'):
                        version = version[1:]
            except Exception:
                version = None
        if not version or version in ('dev', DEFAULT_SW_CACHE_VERSION):
            # No real version (the Docker image defaults to "dev"): the start time of this server, so
            # every deploy gets a fresh cache and the old one is deleted on activate.
            version = f"{version or 'dev'}-{_STARTED}"

        sw_js = r"""
        const CACHE_NAME = 'homehub-v__VERSION__';
        const PRECACHE = [
          '/',
          '/static/output.css',
          '/static/js/reminders_api.js'
        ];

        self.addEventListener('install', (event) => {
          event.waitUntil(
            caches.open(CACHE_NAME).then(cache => cache.addAll(PRECACHE)).then(() => self.skipWaiting())
          );
        });

        self.addEventListener('activate', (event) => {
          event.waitUntil(
            caches.keys().then(keys => Promise.all(keys.map(k => { if(k !== CACHE_NAME) return caches.delete(k); }))).then(() => self.clients.claim())
          );
        });

        self.addEventListener('push', (event) => {
          let data = {};
          try { data = event.data ? event.data.json() : {}; } catch (e) { data = { body: event.data ? event.data.text() : '' }; }
          const title = data.title || 'HomeHub';
          const show = () => self.registration.showNotification(title, {
            body: data.body || '',
            tag: data.tag || undefined,
            icon: '/static/icons/icon-192.png',
            badge: '/static/icons/icon-192.png',
            data: { url: data.url || '/notifications' },
            requireInteraction: !!data.sticky,
            renotify: data.kind === 'call-missed',
            vibrate: data.kind === 'call' ? [400, 200, 400, 200, 400] : undefined
          });
          if (data.kind === 'call') {
            // A video call: an open Home Hub or Mavae page on screen is already ringing, so only alert when none is.
            event.waitUntil(
              self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
                const open = list.filter((c) => c.visibilityState === 'visible' && new URL(c.url).origin === self.location.origin);
                return open.length ? null : show();
              })
            );
            return;
          }
          if (data.kind !== 'mavae') { event.waitUntil(show()); return; }
          // Mavae device message: if a Home Hub page is showing on the device, it pops the message itself.
          event.waitUntil(
            self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
              const open = list.filter((c) => c.visibilityState === 'visible' && new URL(c.url).origin === self.location.origin);
              if (open.length) { open.forEach((c) => c.postMessage({ type: 'mavae-push' })); return null; }
              return show();
            })
          );
        });

        self.addEventListener('pushsubscriptionchange', (event) => {
          event.waitUntil(
            fetch('/api/notifications/webpush/key').then(r => r.json()).then(k => {
              const pad = '='.repeat((4 - k.public_key.length % 4) % 4);
              const raw = atob((k.public_key + pad).replace(/-/g, '+').replace(/_/g, '/'));
              const key = Uint8Array.from(raw, c => c.charCodeAt(0));
              return self.registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
            }).then(sub => fetch('/api/notifications/webpush/subscribe', {
              method: 'POST', headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ subscription: sub.toJSON() })
            })).catch(() => {})
          );
        });

        self.addEventListener('notificationclick', (event) => {
          event.notification.close();
          const target = (event.notification.data && event.notification.data.url) || '/notifications';
          event.waitUntil(
            self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(list => {
              const already = list.find((c) => new URL(c.url).pathname === target && 'focus' in c);
              if (already) return already.focus();
              for (const c of list) {
                if ('focus' in c) { c.navigate && c.navigate(target); return c.focus(); }
              }
              return self.clients.openWindow(target);
            })
          );
        });

        self.addEventListener('fetch', (event) => {
          const req = event.request;
          const url = new URL(req.url);
          // Only handle GET
          if (req.method !== 'GET') return;

          // Bypass caching for dynamic API endpoints to avoid stale data
          if (url.pathname.startsWith('/api/')) {
            event.respondWith(fetch(req));
            return;
          }

          // Navigation requests: try network, fallback to cache, then to '/'
          if (req.mode === 'navigate') {
            event.respondWith(
              fetch(req)
                .catch(() => caches.match(req))
                .then(res => res || caches.match('/'))
                .then(res => res || new Response(
                  '<!DOCTYPE html><title>Offline</title><h1>You are offline</h1><p>This page is not available offline.</p>',
                  { status: 503, headers: { 'Content-Type': 'text/html' } }
                ))
            );
            return;
          }

          // Scripts and styles: network first, so an update shows up on the next load; the cache is for offline.
          if (url.origin === location.origin && /\.(js|css)$/.test(url.pathname)) {
            event.respondWith(
              fetch(req).then(networkRes => {
                if (networkRes.ok) { const clone = networkRes.clone(); caches.open(CACHE_NAME).then(cache => cache.put(req, clone)); }
                return networkRes;
              }).catch(() => caches.match(req))
            );
            return;
          }

          // Other same-origin files (images, fonts): stale-while-revalidate
          if (url.origin === location.origin) {
            event.respondWith(
              caches.match(req).then(cached => {
                const fetchPromise = fetch(req).then(networkRes => {
                  const clone = networkRes.clone();
                  caches.open(CACHE_NAME).then(cache => cache.put(req, clone));
                  return networkRes;
                }).catch(() => cached);
                return cached || fetchPromise;
              })
            );
          }
        });
        """.replace('__VERSION__', version)

        resp = Response(sw_js, mimetype='application/javascript')
        # Ensure browsers always revalidate sw.js
        resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return resp
    except Exception:
        current_app.logger.exception('Failed to generate service worker script')
        fallback = (
            "self.addEventListener('install',()=>self.skipWaiting());"
            "self.addEventListener('activate',e=>self.clients.claim());"
        )
        resp = Response(fallback, mimetype='application/javascript')
        resp.headers['Cache-Control'] = 'no-cache, no-store, must-revalidate'
        return resp
