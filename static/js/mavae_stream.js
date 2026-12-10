/* Mavae answers as she writes: the first words reach the screen quickly, and each
 * sentence is shown at the moment its voice starts, so what you read is what you hear.
 *
 *   MavaeStream.ask({ url, body, voice, speechUrl, onReveal, onFinal, onState, signal })
 *     onReveal(textSoFar)  called as each sentence appears (and starts being spoken)
 *     onFinal(data)        the finished answer (actions, sources, mood...) once it is all shown
 *     onState('thinking' | 'speaking' | 'idle')
 */
(function (root) {
  'use strict';

  /** Split off finished sentences; the unfinished tail stays in `rest`. */
  function splitSentences(buffer) {
    var done = [], start = 0, re = /[.!?]+["')\]]*\s+|\n+/g, m;
    while ((m = re.exec(buffer))) {
      var end = m.index + m[0].length;
      var sentence = buffer.slice(start, end).replace(/\s+$/, '');
      if (sentence) done.push(sentence);
      start = end;
    }
    return { done: done, rest: buffer.slice(start) };
  }

  /**
   * Plays sentences in order. `prepare(text)` starts at once (so the next voice clip is
   * ready while the current one plays) and may resolve null when there is no voice.
   * `reveal(text)` runs just as that sentence starts. `play(item)` resolves when it ends.
   */
  function createPipe(o) {
    var tail = Promise.resolve();
    var cancelled = false;
    return {
      push: function (text) {
        var ready = Promise.resolve().then(function () { return o.prepare(text); }).catch(function () { return null; });
        tail = tail.then(function () {
          return ready.then(function (item) {
            if (cancelled) return;
            o.reveal(text, !!item);
            return item ? Promise.resolve(o.play(item, text)).catch(function () {}) : undefined;
          });
        });
      },
      reset: function () { tail = tail.then(function () { if (!cancelled && o.reset) o.reset(); }); },
      drain: function () { return tail; },
      cancel: function () { cancelled = true; if (o.stop) o.stop(); }
    };
  }

  /** Read a server-sent-events response, calling onEvent(obj) for each data line. */
  async function readEvents(response, onEvent) {
    var reader = response.body.getReader();
    var dec = new TextDecoder();
    var buf = '';
    for (;;) {
      var r = await reader.read();
      if (r.done) break;
      buf += dec.decode(r.value, { stream: true });
      var parts = buf.split('\n\n');
      buf = parts.pop();
      for (var i = 0; i < parts.length; i++) {
        var line = parts[i].split('\n').filter(function (l) { return l.indexOf('data: ') === 0; }).map(function (l) { return l.slice(6); }).join('');
        if (!line) continue;
        try { onEvent(JSON.parse(line)); } catch (e) { /* ignore a broken line */ }
      }
    }
  }

  function browserVoice(speechUrl, getMood, fast) {
    var current = null;
    return {
      prepare: async function (text) {
        var r = await fetch(speechUrl, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: text, mood: getMood() || null, fast: fast ? true : undefined }) });
        if (r.status !== 200) return null;
        return URL.createObjectURL(await r.blob());
      },
      play: function (url) {
        return new Promise(function (resolve) {
          current = new Audio(url);
          var end = function () { URL.revokeObjectURL(url); resolve(); };
          current.onended = end; current.onerror = end;
          current.play().catch(end);
        });
      },
      stop: function () { if (current) { try { current.pause(); } catch (e) { /* already stopped */ } current = null; } }
    };
  }

  /** Ask Mavae. Resolves with { data, stop } once everything has been shown (and spoken). */
  async function ask(o) {
    var shown = '';        // what is on screen
    var streamed = '';     // everything the server has written so far
    var queued = 0;        // how much of the written text has gone to the pipe
    var mood = null;
    var state = function (s) { if (o.onState) o.onState(s); };
    var voice = o.voice ? (o.engine || browserVoice(o.speechUrl, function () { return mood; }, o.fast)) : null;
    var pipe = createPipe({
      prepare: function (t) { return voice ? voice.prepare(t) : null; },
      play: function (item) { return voice.play(item); },
      reveal: function (t, speaking) { shown += (shown ? ' ' : '') + t; if (o.onReveal) o.onReveal(shown); state(speaking ? 'speaking' : 'thinking'); },
      reset: function () { shown = ''; if (o.onReveal) o.onReveal(''); },
      stop: function () { if (voice && voice.stop) voice.stop(); }
    });
    var stop = function () { pipe.cancel(); };
    if (o.signal) o.signal.addEventListener('abort', stop);
    state('thinking');
    var final = null;
    var response = await (o.fetch || fetch)(o.url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(o.body), signal: o.signal });
    if (response.status === 401) throw Object.assign(new Error('Please sign in'), { code: 401 });
    if (!response.ok || !response.body) throw new Error('stream unavailable');
    await readEvents(response, function (ev) {
      if (ev.type === 'delta') {
        streamed += ev.text;
        var s = splitSentences(streamed.slice(queued));
        s.done.forEach(function (t) { pipe.push(t); });
        queued = streamed.length - s.rest.length;
      } else if (ev.type === 'done') {
        final = ev;
      }
    });
    if (!final) throw new Error('The answer was cut off.');
    mood = final.mood || null;
    // Whatever was not already queued (a short tail, or an instant answer) goes out now.
    var full = String(final.text || '');
    var already = streamed.slice(0, queued);
    var tail = full;
    if (full.indexOf(already) === 0) tail = full.slice(already.length);
    else pipe.reset();   // the finished answer is not what was written so far: show it instead
    splitSentences(tail + ' ').done.forEach(function (t) { pipe.push(t); });
    await pipe.drain();
    state('idle');
    return { data: final, stop: stop };
  }

  var api = { ask: ask, splitSentences: splitSentences, createPipe: createPipe, readEvents: readEvents };
  root.MavaeStream = api;
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
})(typeof window !== 'undefined' ? window : globalThis);
