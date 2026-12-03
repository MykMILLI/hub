import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';
const { splitSentences, createPipe, ask } = createRequire(import.meta.url)('../static/js/mavae_stream.js');

test('sentences split cleanly and the unfinished tail waits', () => {
  assert.deepEqual(splitSentences('Hello there. How are'), { done: ['Hello there.'], rest: 'How are' });
  assert.deepEqual(splitSentences('One! Two? Three.'), { done: ['One!', 'Two?'], rest: 'Three.' });
  assert.deepEqual(splitSentences('Total is 3.5 dollars. Next'), { done: ['Total is 3.5 dollars.'], rest: 'Next' });
  assert.deepEqual(splitSentences('- one\n- two\nthree'), { done: ['- one', '- two'], rest: 'three' });
});

test('each sentence is revealed just as its voice starts, in order, with the next clip prepared early', async () => {
  const log = [];
  const pipe = createPipe({
    prepare: async t => { log.push('prep ' + t); await new Promise(r => setTimeout(r, t === 'A.' ? 30 : 1)); return t; },
    reveal: (t, speaking) => log.push('show ' + t + (speaking ? '' : ' (silent)')),
    play: async t => { log.push('play ' + t); await new Promise(r => setTimeout(r, 20)); log.push('end ' + t); },
  });
  pipe.push('A.'); pipe.push('B.');
  await pipe.drain();
  assert.deepEqual(log, ['prep A.', 'prep B.', 'show A.', 'play A.', 'end A.', 'show B.', 'play B.', 'end B.']);
});

test('with no voice the text is shown straight away', async () => {
  const shown = [];
  const pipe = createPipe({ prepare: () => null, reveal: (t, s) => shown.push([t, s]), play: () => { throw new Error('no'); } });
  pipe.push('Hi.'); await pipe.drain();
  assert.deepEqual(shown, [['Hi.', false]]);
});

function sse(events) {
  const enc = new TextEncoder();
  return { ok: true, status: 200, body: new ReadableStream({ start(c) { for (const e of events) c.enqueue(enc.encode('data: ' + JSON.stringify(e) + '\n\n')); c.close(); } }) };
}

test('ask streams, reveals sentence by sentence, then hands back the final answer', async () => {
  const revealed = []; const states = [];
  const { data } = await ask({
    url: '/x', body: {}, voice: false, fetch: async () => sse([
      { type: 'delta', text: 'First one. Seco' }, { type: 'delta', text: 'nd one. Thi' }, { type: 'delta', text: 'rd.' },
      { type: 'done', text: 'First one. Second one. Third.', mood: 'calm', actions: [] }]),
    onReveal: t => revealed.push(t), onState: s => states.push(s),
  });
  assert.equal(revealed.at(-1), 'First one. Second one. Third.');
  assert.ok(revealed.length >= 3);
  assert.equal(data.mood, 'calm');
  assert.equal(states.at(-1), 'idle');
});

test('an instant answer (no deltas) still gets shown', async () => {
  const revealed = [];
  await ask({ url: '/x', body: {}, voice: false, fetch: async () => sse([{ type: 'done', text: "15% of 4,200 is 630.", actions: [] }]), onReveal: t => revealed.push(t) });
  assert.equal(revealed.at(-1), '15% of 4,200 is 630.');
});

test('if the final text differs from what streamed, the final text wins', async () => {
  const revealed = [];
  await ask({ url: '/x', body: {}, voice: false, fetch: async () => sse([{ type: 'delta', text: 'Let me look. ' }, { type: 'done', text: 'Saved your note in Drive.', actions: [] }]), onReveal: t => revealed.push(t) });
  assert.equal(revealed.at(-1), 'Saved your note in Drive.');
});
