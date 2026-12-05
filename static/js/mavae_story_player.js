// Kids' corner (templates/mavae_stories.html): Mavae tells stories, reads books
// aloud with a voice per character, and teaches lessons. Everything goes through
// /api/mavae/study (app/blueprints/mavae_study.py) to MILLITOP.
(() => {
  const root = document.getElementById('mavaeStudy');
  if (!root) return;
  const $ = id => document.getElementById(id);
  const NARRATOR = 'af_heart';
  let listener = $('msListener') ? $('msListener').value : '';

  async function call(action, args = {}) {
    const r = await fetch('/api/mavae/study', {
      method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ action, args, listener })
    });
    let body = {};
    try { body = await r.json(); } catch (_) { /* not JSON */ }
    if (!r.ok || body.ok === false) throw new Error(body.error || 'Mavae couldn\'t do that right now.');
    return body;
  }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text != null) node.textContent = text;
    return node;
  }

  function busy(button, on, label) {
    if (!button) return;
    if (on) { button.dataset.label = button.textContent; button.textContent = label || 'Working…'; button.disabled = true; }
    else { button.textContent = button.dataset.label || button.textContent; button.disabled = false; }
  }

  function toast(message, type = 'error') {
    if (typeof window.globalToast === 'function') window.globalToast(message, type);
    else alert(message);
  }

  // ------------------------------------------------------------------ voices
  const voiceCache = new Map();
  function voiceFor(segment) {
    const key = `${segment.voice}|${segment.mood || ''}|${segment.text}`;
    if (!voiceCache.has(key)) {
      voiceCache.set(key, fetch('/api/mavae/study/speech', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text: segment.text, voice: segment.voice, mood: segment.mood || 'warm' })
      }).then(r => (r.status === 200 ? r.blob() : null)).then(b => (b ? URL.createObjectURL(b) : null)).catch(() => null));
    }
    return voiceCache.get(key);
  }
  function forget(segment) {
    const key = `${segment.voice}|${segment.mood || ''}|${segment.text}`;
    const p = voiceCache.get(key);
    voiceCache.delete(key);
    if (p) p.then(url => url && URL.revokeObjectURL(url));
  }

  // ------------------------------------------------------------------ player
  const player = {
    mode: 'story', story: null, lessonId: null, queue: [], index: 0, hasMore: false,
    paused: false, token: 0, audio: new Audio(), resume: null
  };

  function setStatus(text) { $('msStatus').textContent = text || ''; }

  function showPlayer(kind, title, cast) {
    $('msPlayer').hidden = false;
    $('msKind').textContent = kind;
    $('msTitle').textContent = title || '';
    const castBox = $('msCast');
    castBox.replaceChildren(...(cast || []).map(c => el('span', null, c.name)));
    $('msStage').replaceChildren();
    $('msPause').textContent = 'Pause';
    $('msAskBox').hidden = true;
    player.paused = false;
  }

  function addLines(segments, part = 0) {
    for (const [partIndex, segment] of segments.entries()) {
      const line = el('p', 'ms-line');
      if (segment.speaker && segment.speaker !== 'Narrator') line.append(el('span', 'who', segment.speaker));
      line.append(document.createTextNode(segment.text));
      $('msStage').append(line);
      player.queue.push({ ...segment, line, part, partIndex });
    }
  }

  /** Plays one clip; resolves when it ends (or is stopped). */
  function speak(segment, token) {
    return new Promise(resolve => {
      voiceFor(segment).then(url => {
        if (token !== player.token) return resolve();
        if (url) {
          player.audio.src = url;
          player.audio.onended = () => resolve('played');
          player.audio.onerror = () => resolve('novoice');
          if (!player.paused) player.audio.play().catch(() => resolve('novoice'));
          return;
        }
        // Never another voice: stories are only ever read in Mavae's (and her characters') voices.
        resolve('novoice');
      });
    });
  }

  function waitWhilePaused() {
    if (!player.paused) return Promise.resolve();
    return new Promise(resolve => { player.resume = resolve; });
  }

  // Her storytelling voice is prepared ahead on the server; wait until enough is ready to play
  // without stopping (the server works out how much that is), telling the listener how long.
  function aboutTime(seconds) {
    if (seconds < 60) return 'less than a minute';
    const minutes = Math.ceil(seconds / 60);
    return minutes === 1 ? 'about a minute' : `about ${minutes} minutes`;
  }

  async function untilVoiceReady(token) {
    let prepared = false;
    for (;;) {
      const here = player.queue[player.index];
      if (!here) return true;
      let info;
      try {
        if (player.mode === 'story') {
          info = await call('story.audio', { storyId: player.story.id, part: here.part, from: here.partIndex });
        } else {
          const segments = player.queue.slice(player.index).map(({ text, voice, mood }) => ({ text, voice, mood }));
          if (!prepared) { await call('audio.prepare', { segments }); prepared = true; }
          info = await call('audio.ready', { segments });
        }
      } catch (_) {
        return token === player.token; // can't tell: just play (lines are voiced on demand)
      }
      if (token !== player.token) return false;
      if (info.can_start) { setStatus(''); return true; }
      setStatus(`Mavae is getting her storytelling voice ready… ${aboutTime(info.wait_seconds || 30)}. It will start by itself.`);
      await new Promise(r => setTimeout(r, 8000));
      if (token !== player.token) return false;
    }
  }

  async function run(token) {    while (token === player.token) {
      await waitWhilePaused();
      if (token !== player.token) return;
      if (player.index >= player.queue.length) {
        if (!player.hasMore || player.mode !== 'story') { setStatus(player.mode === 'story' ? 'The end.' : 'That\'s the lesson.'); return; }
        setStatus('Mavae is getting the next part ready…');
        try {
          const next = await call('story.next', { storyId: player.story.id });
          if (token !== player.token) return;
          if (next.done || !next.part) { setStatus(next.say || 'The end.'); return; }
          player.hasMore = Boolean(next.has_more);
          addLines(next.part.segments || [], next.part.position);
          setStatus('');
          if (!(await untilVoiceReady(token))) return;
        } catch (error) { setStatus(error.message); return; }
        continue;
      }
      const segment = player.queue[player.index];
      player.queue.slice(player.index + 1, player.index + 3).forEach(voiceFor);
      player.queue.forEach((s, i) => s.line.classList.toggle('now', i === player.index));
      segment.line.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      let result = await speak(segment, token);
      forget(segment);
      if (token !== player.token) return;
      if (result === 'novoice') {
        await new Promise(r => setTimeout(r, 1500));
        if (token !== player.token) return;
        result = await speak(segment, token);
        forget(segment);
        if (token !== player.token) return;
      }
      if (result === 'novoice') {
        pause(true);
        setStatus('Mavae\'s voice isn\'t available right now. Press "Keep going" to try again.');
        continue;
      }
      player.index += 1;
    }
  }

  function stopSound() {
    player.audio.pause();
    player.audio.removeAttribute('src');
  }

  function start(mode, response, extra = {}) {
    player.token += 1;
    stopSound();
    Object.assign(player, { mode, queue: [], index: 0, story: response.story || null, hasMore: Boolean(response.has_more), lessonId: extra.lessonId || null });
    showPlayer(extra.kind || (response.story && response.story.kind === 'book' ? 'Reading aloud' : 'Story'),
      extra.title || (response.story && response.story.title), response.story && response.story.cast);
    addLines((response.part && response.part.segments) || extra.segments || [], response.part ? response.part.position : 0);
    setStatus(response.story && response.story.note ? response.story.note : '');
    $('msPlayer').scrollIntoView({ behavior: 'smooth', block: 'start' });
    const token = player.token;
    untilVoiceReady(token).then(ok => { if (ok) run(token); });
  }

  function pause(on) {
    player.paused = on;
    $('msPause').textContent = on ? 'Keep going' : 'Pause';
    if (on) {
      player.audio.pause();
    } else {
      if (player.audio.src && player.audio.paused && !player.audio.ended) player.audio.play().catch(() => {});
      if (player.resume) { const r = player.resume; player.resume = null; r(); }
    }
  }

  $('msPause').addEventListener('click', () => pause(!player.paused));
  $('msStop').addEventListener('click', () => {
    player.token += 1;
    stopSound();
    $('msPlayer').hidden = true;
    loadLibrary();
  });
  $('msAsk').addEventListener('click', () => {
    pause(true);
    $('msAskBox').hidden = false;
    $('msQuestion').focus();
  });
  async function ask() {
    const question = $('msQuestion').value.trim();
    if (!question) return;
    const button = $('msAskSend');
    busy(button, true, 'Thinking…');
    try {
      const reply = player.mode === 'lesson'
        ? await call('lesson.ask', { lessonId: player.lessonId, question })
        : await call('story.ask', { storyId: player.story.id, question });
      $('msQuestion').value = '';
      $('msAskBox').hidden = true;
      const answer = { speaker: 'Mavae', voice: NARRATOR, mood: 'warm', text: reply.answer || '' };
      const line = el('p', 'ms-line now');
      line.append(el('span', 'who', `You asked: ${question}`), el('br'), el('span', 'who', 'Mavae'), document.createTextNode(answer.text));
      const current = player.queue[player.index];
      if (current) current.line.before(line);
      else $('msStage').append(line);
      line.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      // Her answer plays on its own, then the story carries on from where it stopped.
      const clip = await voiceFor(answer);
      if (clip) {
        const a = new Audio(clip);
        await new Promise(resolve => { a.onended = resolve; a.onerror = resolve; a.play().catch(resolve); });
        URL.revokeObjectURL(clip);
      }
      voiceCache.delete(`${answer.voice}|${answer.mood}|${answer.text}`);
      setStatus('Press "Keep going" when you\'re ready.');
    } catch (error) { toast(error.message); } finally { busy(button, false); }
  }
  $('msAskSend').addEventListener('click', ask);
  $('msQuestion').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); ask(); } });

  // ------------------------------------------------------------------ tabs
  function showTab(name) {
    document.querySelectorAll('.ms-tab').forEach(t => t.setAttribute('aria-selected', String(t.dataset.tab === name)));
    document.querySelectorAll('[data-panel]').forEach(p => { p.hidden = p.dataset.panel !== name; });
  }
  document.querySelectorAll('.ms-tab').forEach(t => t.addEventListener('click', () => showTab(t.dataset.tab)));

  // ------------------------------------------------------------------ library
  let library = { courses: [], books: [], stories: [] };
  function card(title, meta, actions) {
    const item = el('div', 'ms-item');
    item.append(el('b', null, title), el('small', null, meta));
    const row = el('div', 'ms-row');
    row.style.marginTop = '8px';
    for (const [label, fn, secondary] of actions) {
      const b = el('button', secondary ? 'ms-btn secondary' : 'ms-btn', label);
      b.type = 'button';
      b.addEventListener('click', async () => {
        busy(b, true);
        try { await fn(); } catch (error) { toast(error.message); } finally { busy(b, false); }
      });
      row.append(b);
    }
    item.append(row);
    return item;
  }
  function empty(text) { return el('p', 'opacity-75', text); }

  // How ready her voice is for each saved story ('Ready to play' or a percentage).
  const storyVoice = new Map();
  let lastStories = [];
  let voiceTimer = null;

  function renderStories(stories) {
    lastStories = stories;
    $('msStories').replaceChildren(...(stories.length ? stories.map(s => {
      const v = storyVoice.get(s.id);
      const badge = v ? (v.ready ? ' · ✓ Ready to play' : v.percent > 0 ? ` · Getting ready (${v.percent}%)` : '') : '';
      return card(s.title,
        `${s.minutes} min · ${s.kind === 'classic' ? 'a classic' : s.kind === 'inspired' ? 'inspired by a favourite' : 'Mavae\'s own'}${badge}`, [
          ['Continue', async () => {
            const saved = await call('story.get', { storyId: s.id });
            start('story', await call('story.next', { storyId: s.id, part: Math.min(saved.position || 0, s.parts_total - 1) }));
          }],
          ['From the start', async () => start('story', await call('story.next', { storyId: s.id, part: 0 })), true]
        ]);
    }) : [empty('No stories yet. Ask for one above!')]));
  }

  async function refreshStoryVoices() {
    clearTimeout(voiceTimer);
    let reply;
    try { reply = await call('story.list', { voice: true }); } catch (_) { return; }
    let preparing = false;
    for (const s of reply.stories || []) {
      if (!s.voice) continue;
      storyVoice.set(s.id, s.voice);
      if (!s.voice.ready && s.voice.percent > 0) preparing = true;
    }
    renderStories(lastStories);
    // Keep the badges moving while a story is being voiced (and the page is open).
    if (preparing && !document.hidden) voiceTimer = setTimeout(refreshStoryVoices, 30000);
  }

  async function loadLibrary() {
    try {
      library = await call('library');
    } catch (error) {
      ['msStories', 'msBooks', 'msCourses'].forEach(id => $(id).replaceChildren(empty(error.message)));
      return;
    }
    const stories = (library.stories || []).filter(s => s.kind !== 'book');
    renderStories(stories);
    refreshStoryVoices();

    const books = library.books || [];
    $('msBooks').replaceChildren(...(books.length ? books.map(b => card(b.title,
      `${b.author ? b.author + ' · ' : ''}${b.chapter_count || '?'} chapters · for ${b.audience === 'kids' ? 'kids' : 'grown-ups'}`, [
        ['Read it to me', async () => start('story', await call('book.read', { bookId: b.id }))],
        ['From the start', async () => start('story', await call('book.read', { bookId: b.id, part: 0 })), true]
      ])) : [empty('No books yet. Add an EPUB or PDF above.')]));
    const select = $('msCourseBook');
    select.replaceChildren(el('option', null, '(none)'), ...books.map(b => { const o = el('option', null, b.title); o.value = b.id; return o; }));
    select.firstChild.value = '';

    const courses = library.courses || [];
    $('msCourses').replaceChildren(...(courses.length ? courses.map(c => card(c.title,
      `${c.subject || ''}${c.level ? ' · ' + c.level : ''}`, [['Open', () => openCourse(c.id)]])) : [empty('No classes yet.')]));
  }

  // ------------------------------------------------------------------ stories & books
  $('msTell').addEventListener('click', async () => {
    const prompt = $('msPrompt').value.trim();
    if (!prompt) { $('msPrompt').focus(); return; }
    const button = $('msTell');
    busy(button, true, 'Mavae is writing…');
    try {
      const reply = await call('story.start', { prompt, minutes: Number($('msMinutes').value), audience: $('msAudience') ? $('msAudience').value : 'kids', listener: listener || root.dataset.me });
      $('msPrompt').value = '';
      start('story', reply);
      loadLibrary();
    } catch (error) { toast(error.message); } finally { busy(button, false); }
  });

  $('msLater').addEventListener('click', async () => {
    const prompt = $('msPrompt').value.trim();
    if (!prompt) { $('msPrompt').focus(); return; }
    const button = $('msLater');
    busy(button, true, 'Mavae is writing…');
    try {
      const reply = await call('story.start', { prompt, minutes: Number($('msMinutes').value), later: true,
        audience: $('msAudience') ? $('msAudience').value : 'kids', listener: listener || root.dataset.me });
      $('msPrompt').value = '';
      storyVoice.set(reply.story.id, { percent: 1, ready: false });
      await loadLibrary();
      toast(`Mavae is getting "${reply.story.title}" ready. It will say Ready to play below.`, 'success');
    } catch (error) { toast(error.message); } finally { busy(button, false); }
  });

  $('msUpload').addEventListener('click', async () => {
    const file = $('msFile').files[0];
    if (!file) { $('msFile').click(); return; }
    if (file.size > 40 * 1024 * 1024) { toast('That file is too large (40 MB at most).'); return; }
    const button = $('msUpload');
    busy(button, true, 'Reading the book…');
    try {
      const q = new URLSearchParams({ name: file.name, audience: $('msBookAudience').value, listener });
      const r = await fetch(`/api/mavae/study/upload?${q}`, { method: 'POST', credentials: 'same-origin', body: file, headers: { 'Content-Type': 'application/octet-stream' } });
      const body = await r.json().catch(() => ({}));
      if (!r.ok || body.ok === false) throw new Error(body.error || 'Mavae couldn\'t read that book.');
      $('msFile').value = '';
      await loadLibrary();
    } catch (error) { toast(error.message); } finally { busy(button, false); }
  });

  // ------------------------------------------------------------------ learning
  $('msCreateCourse').addEventListener('click', async () => {
    const subject = $('msSubject').value.trim();
    const materialId = $('msCourseBook').value;
    if (!subject && !materialId) { $('msSubject').focus(); return; }
    const button = $('msCreateCourse');
    busy(button, true, 'Mavae is planning…');
    try {
      const made = await call('course.create', { subject, materialId: materialId || undefined, level: $('msLevel').value.trim(), weeks: Number($('msWeeks').value) || 4 });
      $('msSubject').value = '';
      await loadLibrary();
      showCourse(made);
    } catch (error) { toast(error.message); } finally { busy(button, false); }
  });

  async function openCourse(courseId) { showCourse(await call('course.get', { courseId })); }

  function showCourse(data) {
    $('msCourse').hidden = false;
    $('msLesson').hidden = true;
    $('msCourseTitle').textContent = data.course.title;
    $('msCourseDesc').textContent = data.course.description || '';
    const label = { 'not started': 'Not started', started: 'Started', reteach: 'Let\'s try again', done: 'Done ✓' };
    $('msLessons').replaceChildren(...data.lessons.map(l => card(`${l.position}. ${l.title}`, `${l.unit || ''} · ${label[l.status] || l.status}`,
      [[l.status === 'done' ? 'Review' : 'Start', () => openLesson(l.id)]])));
    $('msCourse').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  $('msCourseClose').addEventListener('click', () => { $('msCourse').hidden = true; $('msLesson').hidden = true; });

  let lesson = null;
  async function openLesson(lessonId) {
    lesson = await call('lesson.start', { lessonId });
    const c = lesson.content;
    $('msLesson').hidden = false;
    $('msLessonTitle').textContent = lesson.lesson.title;
    const body = $('msLessonBody');
    body.replaceChildren(el('p', 'font-semibold', c.hook || ''));
    for (const s of c.sections || []) {
      body.append(el('h4', null, s.heading), el('p', null, s.body));
      if (s.example) body.append(el('p', 'example', s.example));
    }
    if (c.activity) body.append(el('h4', null, 'Try this'), el('p', null, c.activity));
    if (c.summary) body.append(el('h4', null, 'Remember'), el('p', null, c.summary));
    const form = $('msCheck');
    form.replaceChildren(...(c.check || []).map((q, i) => {
      const box = el('div', 'ms-q');
      box.append(el('b', null, `${i + 1}. ${q.prompt}`));
      const choices = q.type === 'truefalse' ? ['True', 'False'] : q.type === 'choice' ? (q.choices || []) : null;
      if (choices) {
        for (const choice of choices) {
          const label = el('label');
          const input = el('input');
          Object.assign(input, { type: 'radio', name: q.id, value: choice });
          label.append(input, document.createTextNode(` ${choice}`));
          box.append(label);
        }
      } else {
        const input = el('input', 'ms-input');
        input.name = q.id;
        input.maxLength = 2000;
        box.append(input);
      }
      return box;
    }));
    $('msCheckResult').replaceChildren();
    $('msLessonAnswer').replaceChildren();
    $('msLesson').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }
  $('msLessonClose').addEventListener('click', () => { $('msLesson').hidden = true; });

  $('msLessonRead').addEventListener('click', () => {
    if (!lesson) return;
    const c = lesson.content;
    const parts = [c.hook, ...(c.sections || []).flatMap(s => [s.heading + '.', s.body, s.example]), c.activity && `Try this: ${c.activity}`, c.summary && `Remember: ${c.summary}`];
    const segments = parts.filter(Boolean).flatMap(text => (String(text).match(/[^.!?]+[.!?]*\s*/g) || [text])
      .reduce((out, sentence) => {
        if (out.length && (out[out.length - 1] + sentence).length < 400) out[out.length - 1] += sentence;
        else out.push(sentence);
        return out;
      }, []).map(t => ({ speaker: 'Narrator', voice: NARRATOR, mood: 'teaching', text: t.trim() })).filter(s => s.text));
    start('lesson', {}, { kind: 'Lesson', title: lesson.lesson.title, segments, lessonId: lesson.lesson.id });
  });

  $('msLessonAsk').addEventListener('click', async () => {
    const question = $('msLessonQ').value.trim();
    if (!question || !lesson) return;
    const button = $('msLessonAsk');
    busy(button, true, 'Thinking…');
    try {
      const reply = await call('lesson.ask', { lessonId: lesson.lesson.id, question });
      $('msLessonQ').value = '';
      $('msLessonAnswer').prepend(el('p', null, reply.answer), el('p', 'font-semibold', `You asked: ${question}`));
    } catch (error) { toast(error.message); } finally { busy(button, false); }
  });

  $('msCheckSend').addEventListener('click', async () => {
    if (!lesson) return;
    const answers = {};
    for (const q of lesson.content.check || []) {
      const picked = $('msCheck').querySelector(`[name="${CSS.escape(q.id)}"]:checked`) || $('msCheck').querySelector(`input.ms-input[name="${CSS.escape(q.id)}"]`);
      answers[q.id] = picked ? picked.value : '';
    }
    const button = $('msCheckSend');
    busy(button, true, 'Marking…');
    try {
      const marked = await call('lesson.check', { lessonId: lesson.lesson.id, answers });
      const box = $('msCheckResult');
      box.replaceChildren(el('p', 'font-bold', `Score: ${Math.round((marked.score || 0) * 100)}%`));
      for (const r of marked.results || []) {
        box.append(el('p', `ms-result ${r.credit >= 0.75 ? 'ok' : 'no'}`, `${r.credit >= 0.75 ? '✓' : '✗'} ${r.feedback}${r.credit < 0.75 && r.answer ? ` (Answer: ${r.answer})` : ''}`));
      }
      if (marked.next) {
        box.append(el('p', 'font-semibold', marked.next.say));
        if (marked.next.lessonId) {
          const b = el('button', 'ms-btn', marked.status === 'reteach' ? 'Try it again' : 'Next lesson');
          b.type = 'button';
          b.addEventListener('click', () => openLesson(marked.next.lessonId).catch(error => toast(error.message)));
          box.append(b);
        }
      }
    } catch (error) { toast(error.message); } finally { busy(button, false); }
  });

  // ------------------------------------------------------------------ start
  if ($('msListener')) {
    $('msListener').addEventListener('change', () => {
      listener = $('msListener').value;
      player.token += 1;
      stopSound();
      $('msPlayer').hidden = true;
      $('msCourse').hidden = true;
      $('msLesson').hidden = true;
      loadLibrary();
    });
  }
  const startWith = root.dataset.start;
  if (startWith === 'books' || startWith === 'learn') showTab(startWith);
  else if (startWith) { showTab('stories'); setTimeout(() => $('msPrompt').focus(), 50); }
  loadLibrary();
})();
