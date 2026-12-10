import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { chromium } from 'playwright';

const render = `import json
from app import create_app
from flask import render_template, session
app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'HOMEHUB_CONFIG': {}})
pages = {}
for path, template in [('/mavae', 'mavae.html'), ('/mavae/app?embed=1', 'mavae_app.html'), ('/mavae/app', 'mavae_app.html'), ('/home-screen?embed=1', 'home_screen.html')]:
    with app.test_request_context(path):
        session['current_member'] = 'Mykal'
        pages[path] = render_template(template, actor_name='Mykal', moodist_url='', millitoptv_url='', hub_name='Home', config={})
print(json.dumps(pages))
`;
const html = JSON.parse(execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-c', render], {
  encoding: 'utf8', env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
}));
const helper = readFileSync(new URL('../static/js/mavae.js', import.meta.url), 'utf8');

async function setup(browser, lock = '') {
  const page = await browser.newPage({ viewport: { width: 390, height: 700 }, hasTouch: true });
  const errors = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.addInitScript(() => {
    if (!localStorage.getItem('testInit')) {
      localStorage.setItem('mavae.listen', 'off');
      localStorage.setItem('testInit', '1');
    }
    localStorage.setItem('mavaeNamed', '1');
    window.stops = 0;
    window.MavaeMic = { start: () => new Promise((resolve) => { window.resolveMic = () => resolve(() => { window.stops++; }); }) };
    window.WebSocket = class {
      constructor() { this.readyState = 1; setTimeout(() => this.onopen?.(), 0); }
      send() {}
      close() { this.readyState = 3; }
    };
  });
  const device = { key: 'test', name: 'Kitchen', settings: { screen_lock: lock, schedule: { morning: '06:30', day: '09:00', bedtime: '19:00', night: '20:30' } } };
  const me = { name: 'Mykal', prefs: { start_page: 'home', sleep_timer: 5, auto_routines: false } };
  await page.route('**/*', async (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === '/mavae') return route.fulfill({ contentType: 'text/html', body: html['/mavae'] });
    if (url.pathname === '/mavae/app') return route.fulfill({ contentType: 'text/html', body: html[url.searchParams.has('embed') ? '/mavae/app?embed=1' : '/mavae/app'] });
    if (url.pathname === '/home-screen') return route.fulfill({ contentType: 'text/html', body: html['/home-screen?embed=1'] });
    if (url.pathname === '/static/js/mavae.js') return route.fulfill({ contentType: 'text/javascript', body: helper });
    if (url.pathname.startsWith('/static/')) return route.fulfill({ contentType: 'text/javascript', body: '' });
    let body = { ok: true };
    if (url.pathname === '/api/mavae/devices/register') body = { ok: true, device, me };
    if (url.pathname.endsWith('/poll')) body = { ok: true, device, me, messages: [], notifications: { unread: 0, items: [] } };
    if (url.pathname === '/api/mavae/ears/ticket') body = { ok: true, url: 'ws://homehub.test/ears' };
    if (url.pathname === '/api/mavae/conversations') body = { ok: true, conversations: [] };
    return route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
  });
  return { page, errors };
}

async function swipe(frame, selector, start, end) {
  await frame.locator(selector).evaluate((target, points) => {
    const touch = (x, y) => new Touch({ identifier: 1, target, clientX: x, clientY: y });
    const first = touch(points[0], 200), last = touch(points[1], 200);
    target.dispatchEvent(new TouchEvent('touchstart', { bubbles: true, touches: [first], changedTouches: [first] }));
    target.dispatchEvent(new TouchEvent('touchend', { bubbles: true, touches: [], changedTouches: [last] }));
  }, [start, end]);
}

test('Mavae App swipes, screen lock and microphone lifecycle', async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    const { page, errors } = await setup(browser);
    await page.goto('http://homehub.test/mavae');
    await page.locator('.dot[data-goto="homescreen"]').click();
    await page.waitForSelector('#homeFrame[src]');
    await page.evaluate(() => localStorage.setItem('mavae.listen', 'on'));
    const home = page.frameLocator('#homeFrame');
    await home.locator('body').waitFor();
    await swipe(home, 'body', 320, 80);
    const app = page.frameLocator('#mavaeAppFrame');
    await app.locator('#helloTitle').waitFor();
    assert.equal(await app.locator('#mavaeEar').getAttribute('aria-pressed'), 'false');
    await app.locator('#newBtn').click();
    assert.equal(await app.locator('body').evaluate(() => location.search), '?embed=1');
    await swipe(app, '#main', 80, 320);
    await page.waitForFunction(() => document.querySelector('.dot[data-goto="homescreen"]').classList.contains('on'));
    await swipe(home, 'body', 320, 80);
    await page.waitForFunction(() => document.querySelector('.dot[data-goto="mavaeapp"]').classList.contains('on'));
    await app.locator('#menuBtn').click();
    await swipe(app, '#drawer', 320, 80);
    assert.equal(await page.locator('[data-goto="mavaeapp"]').evaluate((el) => el.classList.contains('on')), true);
    await app.locator('#scrim').click({ position: { x: 370, y: 200 } });
    await swipe(app, '#main', 320, 80);
    await page.waitForFunction(() => document.querySelector('[data-goto="house"]').classList.contains('on'));
    await page.locator('[data-goto="mavaeapp"]').click();
    await swipe(app, '#input', 80, 320);
    assert.equal(await page.locator('[data-goto="mavaeapp"]').evaluate((el) => el.classList.contains('on')), true);
    await app.locator('#micBtn').click();
    await app.locator('body').evaluate(() => new Promise((resolve) => {
      const wait = () => window.resolveMic ? resolve() : setTimeout(wait, 10); wait();
    }));
    await page.locator('.dot[data-goto="homescreen"]').click();
    await app.locator('body').evaluate(() => window.resolveMic());
    await app.locator('body').evaluate(() => new Promise((resolve) => setTimeout(resolve, 50)));
    assert.equal(await app.locator('body').evaluate(() => window.stops), 1);
    assert.equal(await app.locator('#micBtn').evaluate((el) => el.classList.contains('live')), false);
    assert.deepEqual(errors, []);
    await page.close();

    const locked = await setup(browser, 'mavaeapp');
    await locked.page.goto('http://homehub.test/mavae');
    const lockedApp = locked.page.frameLocator('#mavaeAppFrame');
    await lockedApp.locator('#helloTitle').waitFor();
    await swipe(lockedApp, '#main', 80, 320);
    await locked.page.waitForTimeout(300);
    assert.equal(await locked.page.locator('[data-goto="mavaeapp"]').evaluate((el) => el.classList.contains('on')), true);
    assert.deepEqual(locked.errors, []);
    await locked.page.close();

    const standalone = await setup(browser);
    await standalone.page.goto('http://homehub.test/mavae/app');
    await standalone.page.evaluate(() => localStorage.setItem('mavae.listen', 'on'));
    await standalone.page.reload();
    assert.equal(await standalone.page.locator('#mavaeEar').getAttribute('aria-pressed'), 'true');
    await standalone.page.locator('#newBtn').click();
    assert.equal(new URL(standalone.page.url()).search, '');
    assert.deepEqual(standalone.errors, []);
    await standalone.page.close();
  } finally {
    await browser.close();
  }
});
