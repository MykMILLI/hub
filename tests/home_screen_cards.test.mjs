import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { chromium } from 'playwright';

const render = `from app import create_app
from flask import render_template
app = create_app({'TESTING': True, 'SQLALCHEMY_DATABASE_URI': 'sqlite://', 'SECRET_KEY': 'test', 'HOMEHUB_CONFIG': {}})
with app.test_request_context('/home-screen?embed=1'):
    print(render_template('home_screen.html', actor_name='Test', hub_name='Home', config={}, millitoptv_url='https://example.test'))
`;

test('home cards expand, shopping chooses a list, and inspiration stays put', async () => {
  const html = execFileSync(process.platform === 'win32' ? 'python' : 'python3', ['-c', render], {
    encoding: 'utf8', env: { ...process.env, PYTHONIOENCODING: 'utf-8' },
  });
  const browser = await chromium.launch({ headless: true });
  try {
    for (const viewport of [{ width: 1280, height: 800 }, { width: 390, height: 640 }]) {
      const page = await browser.newPage({ viewport });
      const errors = [];
      let updates = 0;
      page.on('pageerror', (error) => errors.push(error.message));
      await page.clock.install({ time: new Date('2026-12-03T12:00:00') });
      await page.route('**/*', async (route) => {
        const url = new URL(route.request().url());
        let body = { ok: true };
        if (url.pathname === '/home-screen') return route.fulfill({ contentType: 'text/html', body: html });
        if (url.pathname.startsWith('/static/')) return route.fulfill({ contentType: 'text/javascript', body: '' });
        if (url.pathname === '/api/home-screen/summary') body = { ok: true, access: { shopping_list: true, chores: true, shared_calendar: true, reward_system: true }, people: [], household: [], memos: [] };
        if (url.pathname === '/api/shopping/lists') body = { ok: true, lists: [{ id: 1, name: 'Groceries', is_default: true }, { id: 2, name: 'Hardware' }] };
        if (url.pathname === '/api/shopping/items') body = { ok: true, list_id: Number(url.searchParams.get('list_id') || 1), items: Array.from({ length: 20 }, (_, id) => ({ id: id + 1, item: `Item ${id}` })) };
        if (url.pathname.startsWith('/api/shopping/') && route.request().method() === 'PUT') updates++;
        if (url.pathname === '/api/calendar/events') body = { ok: true, events: [] };
        if (url.pathname === '/api/gold-stars/poster') body = { ok: true, poster: { children: [] } };
        return route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
      });
      await page.goto('http://homehub.test/home-screen?embed=1');
      await page.waitForSelector('[data-grocery]');
      for (const name of ['photos', 'agenda', 'todos', 'memos', 'stars']) {
        const card = page.locator(`[data-expand="${name}"]`);
        await card.click({ position: { x: 10, y: 10 } });
        assert.equal(await card.evaluate((el) => el.classList.contains('card-focus')), true);
        const box = await card.boundingBox();
        assert.ok(box.x >= 15 && box.y >= 15 && box.x + box.width <= viewport.width - 15 && box.y + box.height <= viewport.height - 15);
        await page.locator('#cardClose').click();
      }
      await page.locator('[data-grocery]').first().click();
      assert.equal(updates, 0);
      const sheet = await page.locator('#sheet').boundingBox();
      assert.ok(sheet.x >= 15 && sheet.y >= 15 && sheet.x + sheet.width <= viewport.width - 15 && sheet.y + sheet.height <= viewport.height - 15);
      await page.getByRole('button', { name: 'Hardware' }).click();
      await page.waitForFunction(() => document.querySelectorAll('#groceries [data-grocery]').length === 20);
      assert.equal(await page.locator('#groceryListName').innerText(), 'Hardware');
      await page.locator('[data-grocery]').first().click();
      assert.equal(updates, 1);
      await page.locator('#cardClose').click();
      await page.locator('#inspire').click({ position: { x: 10, y: 10 } });
      assert.equal(await page.locator('.card-focus').count(), 0);
      assert.deepEqual(errors, []);
      await page.close();
    }
  } finally {
    await browser.close();
  }
});
