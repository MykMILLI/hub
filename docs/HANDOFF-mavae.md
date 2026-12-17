# Handoff: Home Hub + MILLITOP "Mavae" work

You are picking up where a previous AI coding session left off. This file tells you what the system is, how we've been working (please keep doing it this way), what is finished, and what's still open. Read it all before changing anything.

---

## 1. The two repos and how they fit together

| | Home Hub | MILLITOP TV |
|---|---|---|
| Repo | `github.com/MykMILLI/hub` | `github.com/MykMILLI/millitoptv` |
| Local clone (owner's Windows PC) | `C:\clones\homehub` | `C:\clones\MILLITOPTV` |
| Branches | Push to **both** `master` and `feature/gold-stars-preview-prototype` (they're kept identical) | Currently on `feat/mavae-drive` (it has some unfinished "mavae-drive" work from another session; see §6) |
| Stack | Flask, SQLAlchemy, SQLite, Jinja templates, vanilla JS | Flutter TV app plus a Node/Express dashboard in `tmp_remote_dashboard/server/`, plus the Python `mavae-ears/` service |
| Runs on | Host `mfin-225`, Docker container `homehub-prod`, database `/app/data/app.db`. Public URL `https://hub.millitop.net` | SSH alias `millitop-host`, container `millitop-tv-dashboard-dashboard-1` |
| Deploy | `./scripts/deploy-225.ps1` | `./tools/web-deploy/deploy-web-app.ps1` |

**Mavae** is the family's AI assistant (the Qwen model). Its parts:
- **Home Hub side** (`app/blueprints/mavae.py`, `mavae_home.py`, `mavae_conversations.py`, `app/services/mavae_actions.py`, `static/js/mavae.js`, `templates/_mavae.html`). It handles sign-in and permissions, runs actions (lists, chores, memos, gold stars, routines) and saves conversations. A `do` plan returned by the server is carried out in the browser by the "runners" in `mavae.js`, using the normal Hub endpoints.
- **MILLITOP side** (`tmp_remote_dashboard/server/hub-mavae-routes.mjs` and the `mavae-*.mjs` files). This is the brain:
  - It calls Ollama `qwen3:8b` through `MILLITOP_AI_OLLAMA_URL`. The persona lives in `mavae-persona.mjs`.
  - Web search goes through SearXNG (`mavae-search.mjs`, container `mavae-search`, at `http://mavae-search:8080`).
  - She learns lessons and shortcuts in `mavae-lessons.mjs`.
  - Her voice is Kokoro TTS (container `mavae-voice`), handled by `mavae-voice.mjs`.
  - The journal is in `mavae-journal.mjs`, stored in the Postgres table `millitop_tv.mavae_journal`.
- **The bridge between them:**
  - The Hub calls MILLITOP's `/api/hub/...` endpoints with the `x-hub-key` header. `_bridge()` in `mavae.py` returns the MILLITOP address and that key.
  - `_who(member)` sends the person along, plus every household email (admins first) in `admin_emails`. MILLITOP uses those emails to work out which household the Hub belongs to.
- **Ears** (`mavae-ears/`): faster-whisper speech-to-text, SpeechBrain ECAPA voiceprints and WebRTC VAD. It runs on `ai-server` (192.168.1.83).
  - A browser gets a one-time ticket from `/api/mavae/ears/ticket`, opens a WebSocket and streams 16 kHz PCM audio (`static/js/mavae_mic.js`).
  - Ears sends back events: `wake`, `listening`, `heard`, `timeout`.
  - The browser can send `{type:'ptt'}` (push-to-talk) or `{type:'ping'}`.
- **Mavae Home devices:** Surface Pros running the `/mavae` page as an always-on family screen. Records: `MavaeDevice` and `MavaeMessage`. Devices get Web Push even when the screen is closed.
- **Other services:** Moodist sleep sounds at `https://sleep.millitop.net`. Home Assistant is reached through MILLITOP's `/api/hub/home/*`.

**Permissions:**
- Family roles rank child 0, extended 1, grown-up 2, admin 3 (`_rank`).
- When Mavae recognises a voice, `_speaking(member, speaker)` can only **narrow** what that person may do, never widen it.
- Every new Hub route needs an entry in the module-permission maps in `app/__init__.py`: `exact_route_map`, or the prefix map. Mavae routes use the `home_screen` module.
- The built-in **Administrator** account is the shared home-device sign-in. It is hidden from the app (`is_system_account`) and works like a kiosk for gold stars.

---

## 2. How we worked (please keep this workflow)

This workflow is what made it possible to build a lot quickly without breaking the live house.

1. **The owner describes what they want in plain language**, often several features in one message. Restate them as a short task list, then build. Only ask questions when a wrong guess would be expensive or can't be undone.
2. **Every change comes with tests.**
   - Hub: pytest files in `tests/`, especially `test_mavae*.py`, `test_millitop_bridge.py` and `test_gold_stars_v1.py`.
   - MILLITOP: `node --test` files next to each `.mjs`.
   - Tests fake outside services by monkeypatching `requests.post` and `_bridge`, never by calling the real ones.
3. **Deploys go through PowerShell one-liners that test first and stop on failure.** The owner copies one command; it pulls, runs the tests, and deploys only if everything passes. If anything fails it prints "paste this to Claude/the agent". The owner pastes the output back, and you fix the problem. The Hub one is:
   ```powershell
   cd C:\clones\homehub; git pull --ff-only origin master; if ($LASTEXITCODE -ne 0) { Write-Host "STOP: git pull failed - paste this to the agent" } else { python -m pytest tests/test_mavae.py tests/test_mavae_conversations.py tests/test_mavae_home_actions.py tests/test_mavae_journal.py tests/test_millitop_bridge.py tests/test_gold_stars_v1.py tests/test_rewards_api.py tests/test_app_modules_api.py tests/test_home_surface_regressions.py -q; if ($LASTEXITCODE -ne 0) { Write-Host "Tests failed - paste the output to the agent" } else { ./scripts/deploy-225.ps1 } }
   ```
   When you add a new test file, add it to this list and tell the owner.
4. **Diagnose with read-only scripts before guessing.** When something fails in production, write a small script that only reads (for example `scripts/mavae/diagnose-emails.sh` or `tools/diagnose-homehub-household.sh`). The owner runs it and pastes the output. That's how we found that MILLITOP's database is missing the `household_features` table.
5. **Reply to the owner in plain language.** Say what changed, what to run and what to try afterwards. Don't recap every step. Write code comments and docstrings in plain English too; the existing files show the style.
6. **Small, focused commits** with clear messages. Push the Hub to both branches. MILLITOP changes are usually left for the owner to commit; give them the exact `git add …` list.
7. **Windows line endings:** files in `C:\clones\MILLITOPTV` that use CRLF must stay CRLF. An earlier edit accidentally converted `live_tv_screen.dart` to LF; don't let that happen again.
8. **Jinja gotcha:** `${{` in a template's JavaScript is read as a Jinja tag. Put the text in a JS constant instead. In `<style>` blocks, always keep a space after `{` because `{#` starts a Jinja comment.
9. **CSS gotcha:** the global `[hidden]{display:none!important}` is needed because `.panel.plain` overrode the `hidden` attribute.

### Security rules (must keep)
- Never put passwords, API keys or the bridge key in code, commits or chat. The owner sets secrets themselves, either in the Hub's Settings or as environment variables on the server.
- Don't create accounts or set passwords for the owner. Point them to the right screen instead. For example, they link the home-device email and set its password under **Settings → Home device sign-in**.
- When the owner pastes a secret into chat, suggest they change it.
- Child safety: the kids use this. Mavae's search has safe search on (`safesearch=1`). Kids can't change house devices or undo locks.

---

## 3. What was just finished (Dec 1, 2026)

**Home Hub, already pushed** (`f8ca128` and `5f22820`):
- **Saved conversations:**
  - Models `MavaeConversation` and `MavaeTurn`. `/api/mavae/chat` saves every exchange for the person speaking, or the signed-in person.
  - API: `GET /api/mavae/conversations?q=`, `GET /api/mavae/conversations/<id>`, `POST /api/mavae/conversations/<id>/delete`.
  - "Pick up where we left off" or "where were we?" reopens the last conversation without calling the model.
- **The Mavae app** at `/mavae/app` (`templates/mavae_app.html`):
  - An installable, Perplexity-style page that works on phones and tablets, with its own manifest at `/mavae/app/manifest.webmanifest`.
  - Features: conversation drawer, push-to-talk (ears first, the browser's own speech recognition as a fallback), spoken replies paced by her mood, source cards, "Send to a Mavae device", and Undo for actions.
- **Hub panel changes:** 🕘 past conversations, ＋ new chat, source links, mood sent along with speech requests, and `window.Mavae.run(plan, as)` / `window.Mavae.undo` for the app to use.
- **Install fix:** browsers fetch the manifest **without cookies**. With Supabase sign-in on, `/manifest.webmanifest` and `/sw.js` were redirecting to the login page, so "Install app" disappeared in Chrome, Edge and Comet. Those endpoints are now public in `public_endpoints` (`app/blueprints/auth.py`). A "Mavae App" link was added to the sidebar.

**MILLITOP, edited on the owner's PC and NOT yet committed** (21 of 21 node tests pass):
- `mavae-search.mjs` and its test (new): SearXNG client. `wantsSearch()` decides when to search before asking the model; there is also an Ollama `web_search` tool (at most 2 calls) and source handling.
- `hub-mavae-routes.mjs` and its test:
  - `systemPrompt(..., {surface, canSearch})`. Each reply ends with `MOOD: <warm|excited|playful|calm|gentle|sympathetic|serious>`.
  - `askModel` does the search and tool calling. Temperature is 0.75; `num_predict` is 600 for the app and 320 for voice.
  - Replies return `mood` and `sources`; history is capped at 12 messages.
- `mavae-persona.mjs`: a warmer, more conversational persona.
- `mavae-voice.mjs` and its test:
  - `MOOD_PACE` sets speaking speed per mood. `MAVAE_TTS_VOICE_<MOOD>` env vars can override the voice per mood.
  - The mood is included in the audio cache key.
- `tools/setup-mavae-search.ps1` (new): installs the `mavae-search` SearXNG container on the dashboard's network.
- `tools/web-deploy/deploy-web-app.ps1` and `install-web-app.sh` now include the search files.

---

## 4. Outstanding tasks (do these in order)

### A. Get the finished work live (owner runs these; you guide)
1. **Commit and deploy MILLITOP.** Don't include `mavae-drive-schema.sql` or `verify-mavae-drive-schema.mjs`; they belong to other work (see §6).
   ```powershell
   cd C:\clones\MILLITOPTV; git add tmp_remote_dashboard/server/hub-mavae-routes.mjs tmp_remote_dashboard/server/hub-mavae-routes.test.mjs tmp_remote_dashboard/server/mavae-persona.mjs tmp_remote_dashboard/server/mavae-voice.mjs tmp_remote_dashboard/server/mavae-voice.test.mjs tmp_remote_dashboard/server/mavae-search.mjs tmp_remote_dashboard/server/mavae-search.test.mjs tools/setup-mavae-search.ps1 tools/web-deploy/deploy-web-app.ps1 tools/web-deploy/install-web-app.sh; git commit -m "Mavae: web search, moods, warmer persona, app surface"; ./tools/web-deploy/deploy-web-app.ps1
   ```
2. **Install search** (only needed once): `powershell -ExecutionPolicy Bypass -File tools\setup-mavae-search.ps1`
3. **Deploy the Hub** with the one-liner in §2.3.
   - ⚠️ The new Hub tests (`tests/test_mavae_conversations.py`) were **never run**: the previous session's sandbox had no Python packages. If they fail, fix the code or the test. Likely trouble spots:
     - The fake `requests.post` URL matching `/api/hub/mavae`.
     - `mavae_actions.handle` grabbing a test message before it reaches the model.
     - The Supabase install test that changes `HOMEHUB_CONFIG`.
4. **Check by hand after deploying:**
   - Open `https://hub.millitop.net` signed out and confirm Chrome/Edge offers "Install". In Edge it's under ⋯ → Apps → Install; in Chrome, ⋮ → Cast, save and share → Install page as app.
   - Open `/mavae/app` on a phone and install it.
   - Ask "what's the weather this weekend?": the answer should have source cards.
   - Then say "pick up where we left off" on a Mavae Home screen.
   - Check that replies sound mood-paced and that the conversation list matches across devices.
   - Note: the Hub manifest and the Mavae app manifest share scope `/` but have different ids, so they install as two separate apps. If Chrome mixes them up, give the Hub manifest its own `"id": "/"`.

### B. Loose ends from earlier this session
5. **Home-device account:** no `Administrator` row is linked to an email yet. The owner links it and sets the password under **Settings → Home device sign-in** (use "Forgot password" if Supabase admin isn't set up). Don't set the password yourself.
6. **Voice training "couldn't tell which household":** fixed in MILLITOP `c53466a` (`householdFor` now handles the missing `household_features` table, error `42P01`). Confirm it's deployed and that recording voice samples works. If it still fails, run `tools/diagnose-homehub-household.sh` and read the output. The Hub's household emails at the time were Mykal (admin), Rachel (admin), Melody and Avery; Harley has none.

### C. Next phases (planned with the owner, not started)
7. **More human voice.**
   - Kokoro can't really do emotion; only speed and choice of voice change with mood.
   - Look into a self-hosted expressive TTS engine that runs on `ai-server`'s GPU and can take emotion or style cues. Check what's current and its licence before picking one.
   - Keep the `/api/mavae/speech` contract (`{text, mood}` → audio) so nothing else has to change, and keep Kokoro as the fallback.
8. **Learning routines (the "Jarvis level" goal).**
   - Once a few weeks of `mavae_journal` and `MavaeTurn` history exist, find each person's patterns: what they ask at what time and day, usual channels, chores, bedtime.
   - Save them as per-person "habits" with a confidence score.
   - Let Mavae offer them ("It's 7:30, want the morning briefing?") instead of acting on her own. Respect child and grown-up limits.
   - Let people see and delete what she has learned.
9. **Mavae app polish:**
   - Push notifications to the app. Reuse `WebPushSubscription` with a "person" target rather than a device key.
   - Simple offline handling.
   - Rename and pin conversations.
   - Optionally summarise long conversations into the history sent to the model instead of just the last 12 messages.
10. **Search quality:** if SearXNG results look thin, tune the engines in `~/mavae-search/settings.yml` on the server. `MAVAE_SEARCH=off` turns search off.

---

## 5. Key files cheat sheet

**Home Hub**
- `app/blueprints/mavae.py`: chat (`api_mavae_chat` saves the conversation, then calls `_mavae_chat_core`, which goes to MILLITOP), speech, ears ticket, `_bridge`, `_who`, `_speaking`, `_rank`, `_MOODS`, `_clean_sources`.
- `app/blueprints/mavae_conversations.py`: conversation memory, the app page and its manifest.
- `app/blueprints/mavae_home.py`: Mavae Home devices, messages, routines, locks, the House tab, weather and news.
- `app/blueprints/auth.py`: the sign-in guard (`public_endpoints`).
- `app/__init__.py`: `ensure_column` migrations and the module-permission maps. `db.create_all()` creates new tables at startup.
- `static/js/mavae.js`, `mavae_mic.js`, `mavae_voice.js`, `mavae_device_inbox.js`, `family_album_player.js`.
- `templates/_mavae.html` (panel on every page), `mavae.html` (the device screen), `mavae_app.html` (the app).

**MILLITOP**
- `tmp_remote_dashboard/server/hub-mavae-routes.mjs`, `mavae-search.mjs`, `mavae-persona.mjs`, `mavae-voice.mjs`, `mavae-lessons.mjs`, `mavae-journal.mjs`.
- `mavae-ears/app.py` and `ears_core.py`.
- `tools/web-deploy/*`, `tools/setup-mavae-search.ps1`.

## 6. Watch out for
- **The `feat/mavae-drive` branch** in MILLITOP has uncommitted `mavae-drive-schema.sql` and `verify-mavae-drive-schema.mjs` from a different session. Ask the owner before touching them.
- **Two sessions once worked on the Hub at the same time** and the histories split. If `git pull --ff-only` fails, don't force-push; merge carefully and keep both sets of work.
- **Settings changes need a commit:** `gs.set_setting` only stages a change, so call `db.session.commit()` after it.
- **Config values can be blank:** the weather latitude and longitude in config may be `''`, so parse them with `_num()`.
- **`admin_name` in config can be a real person:** the home-device account must always be the built-in Administrator.

---

## 7. Fitness + Coach Mavae (started Dec 5, 2026)

**The owner's request:** connect their self-hosted **wger** (on `millitop-host`, 192.168.1.36), bring workouts over from a **Galaxy Watch**, and build a modern, motivating fitness dashboard in the Hub. It should cover:
- calories, including resting burn (so everyone needs a health profile);
- logging workouts and building custom ones;
- progress graphs and goals: sport training, weight loss and so on;
- motivational quotes and a photo wall;
- **Coach Mavae**, who trains, coaches, plans and motivates. Her training is built on the **NASM-CPT** (OPT model) and **ACE-CPT** (IFT model) methods. Her meal plans are built on **NASM-CNC** and **Precision Nutrition Level 1** practices.

### Decisions already made (with the owner)
- **wger:** every family member links their **own** wger account by pasting their API key in Settings → Fitness. The Hub talks to wger from the server; the key is stored server-side and never sent to the browser.
- **Galaxy Watch:** a **small Android app** ("Mavae Health", Flutter, lives in the MILLITOP repo) reads **Health Connect**, which Samsung Health already writes to. Every hour it sends workouts, steps, active and resting calories, heart rate, sleep and weight to the Hub at `POST /api/fitness/health-sync`. It authenticates with a per-person sync token created in Settings → Fitness.
- **Photos:** don't pull photos of real athletes or models from the web. The Motivation wall shows photos the family uploads (stored by the Hub). Quotes are original, written by us.
- **Coach claims:** Mavae says she *uses* NASM, ACE, NASM-CNC and PN methods. She never claims to *hold* the certifications.
- **Safety:**
  - Use a PAR-Q+-style screening (written in our own words). A "yes" means gentle, low-impact plans and "check with your doctor".
  - Weight loss is capped at about 0.5–1% of body weight a week.
  - Calorie targets never go below the larger of BMR and 1,200 (women) / 1,500 (men).
  - Pregnancy, eating-disorder signs or medical conditions get a referral to a doctor or registered dietitian.
  - **Minors (Avery, Harley):** no calorie targets, no weight-loss goals, no body-weight charts. Show play, sports, skills and streaks instead.
- **Units:** imperial by default (the family is in the US). Everything is stored metric (kg, cm, m).
- **Look:** a dark, energetic dashboard (`templates/fitness.html`). The approved mockup screenshots were made with `/tmp/harness/fitmock.py`: a sample-data Flask app, rendered with `python3 /tmp/harness/shot.py <url> <png> w h "<js>"`.

### Calorie maths
- Resting burn (BMR) uses **Mifflin-St Jeor**. With a known body-fat %, use **Katch-McArdle** instead.
- **Resting calories so far today** = BMR × fraction of the day passed. If the watch sends a basal number, use that instead.
- **Active calories** = the watch's active calories if synced; otherwise logged workouts. Logged strength work is estimated with MET values × weight × hours.
- **TDEE** = BMR × activity factor: sedentary 1.2, light 1.375, moderate 1.55, very active 1.725. Once 14+ days of watch data exist, use BMR + the average active calories instead.
- **Daily target:**
  - Fat loss: TDEE − deficit. The deficit gives about 0.5–1% of body weight a week (around 500 kcal for most adults) and respects the floors above.
  - Muscle gain: TDEE + 250. Recomp: TDEE − 200. Everything else: TDEE.
- **Protein:** 1.6–2.2 g per kg of goal weight. Adults default to 0.8 g per lb of goal weight for fat loss or muscle gain, and 0.6 g/lb for general health.
- **PN hand portions per meal:** men 2 palms protein, 2 fists veg, 2 cupped hands carbs, 2 thumbs fats; women 1 of each. Adjust by goal.

### Hub API (contract the page and the watch app use)
| Endpoint | What it does |
|---|---|
| `GET /api/fitness/summary?member=` | Everything the dashboard draws. See the mock in `/tmp/harness/fitmock.py` for the exact shape: profile, today, week, weights, workouts, plan, goals, meals, quote, wall_quotes, photos, coach, watch, wger, members, streak, workouts_week, workouts_goal. |
| `GET/POST /api/fitness/profile`, `POST /api/fitness/profile/preview` | Save or preview the health profile; returns `numbers` (bmr, tdee, target_kcal, protein_g, explain). |
| `POST /api/fitness/weight` | `{member, kg}` |
| `GET/POST /api/fitness/workouts`, `POST /api/fitness/workouts/<id>/delete` | Logged workouts (`sets` list). Pushed to wger when the person has linked it. |
| `GET/POST /api/fitness/routines`, `POST /api/fitness/routines/<id>/delete` | Custom workouts. |
| `GET /api/fitness/exercises?q=` | Search wger's exercise library (cached). Falls back to a built-in list. |
| `GET/POST /api/fitness/goals` | Goals. |
| `POST /api/fitness/photos`, `POST /api/fitness/photos/<id>/delete` | Motivation wall. |
| `POST /api/fitness/coach` | `{member, message}` → `{text, choices, saved}`. Sent to MILLITOP `/api/hub/mavae/coach` with the person's profile and recent data. A plan she makes is saved as a `FitnessPlan`. |
| `POST /api/fitness/health-sync` | Called by the watch app. `Authorization: Bearer <sync token>`. Body: `{workouts:[…], days:[…], weights:[…]}`. Idempotent: matched on `external_id`. |
| `GET/POST /api/fitness/settings` | Link/unlink wger (`{wger_url, wger_key}`); create or revoke a watch sync token (shown once). |

**Permissions:** a person sees their own data. Admins and grown-ups can also open a child's page. A child can never see an adult's page. Module key: `fitness`.

### Status (update this as you go)
- [x] Mockup approved; page `templates/fitness.html`. The kids' view swaps weight for "minutes moving", hides eaten and protein, and shows a streak.
- [x] Hub backend: models (`FitnessProfile`, `FitnessWorkout`, `FitnessDay`, `FitnessWeight`, `FitnessRoutine`, `FitnessPlan`, `FitnessGoal`, `FitnessPhoto`), `app/services/fitness_math.py`, `app/blueprints/fitness.py`.
  - Tests: `tests/test_fitness.py`, `tests/test_fitness_math.py`, `tests/test_wger_client.py`.
  - The maths and wger tests passed in the sandbox. **`test_fitness.py` has not been run yet**: the sandbox has no Flask-SQLAlchemy. It runs in the owner's deploy one-liner.
- [x] wger client `app/services/wger_client.py`.
  - Token auth.
  - Search: `/api/v2/exercise/search/?term=`, with a built-in fallback list.
  - Pushes `workoutsession` and `workoutlog` (falls back to `exercise_base` for older wger) and `weightentry`.
  - Linking lives in the page's **⚙️ Connect** sheet (not Settings): `POST /api/fitness/settings {action: wger_link|wger_unlink|watch_token|watch_revoke|step_goal}`.
- [ ] **Fix the unhealthy wger container.** The owner runs `tools\diagnose-wger.ps1` (MILLITOP repo; read-only, SSHes to `millitop-host`) and pastes the output. The wger port isn't known yet; the Connect sheet suggests `http://192.168.1.36:8000`.
- [x] Watch app `mavae_health/` in the MILLITOP repo (Flutter):
  - Packages: `health` (13–14), `workmanager` 0.10, `http`, `shared_preferences`.
  - Build: `tools\build-mavae-health.ps1`. It runs `flutter create` the first time, then writes the Health Connect manifest, `FlutterFragmentActivity`, minSdk 28 and compileSdk 36, and copies the APK to the Desktop.
  - **Not compiled yet.** No Flutter in the sandbox. If the build fails, fix it from the owner's pasted output.
- [x] Coach Mavae: `tmp_remote_dashboard/server/mavae-coach.mjs` (+ `.test.mjs`, 8 tests passing).
  - Registered in `index.mjs` as `registerMavaeCoachRoutes` and added to the deploy lists.
  - Uses `createStudyModel()` (Ollama JSON schemas).
  - Intents: training plan, meal plan, single workout, goal, chat.
  - Guard rails in code: `safeTraining` (a "yes" on screening forces Phase 1; caps on sets) and `safeMeals` (never under the calorie target).
- [x] Fitness module key `fitness`. The sidebar has a Fitness link. The whole household (except extended family) can open it, kids included.

### Next ideas (not started)
- Route fitness questions asked in the normal Mavae chat (and by voice on Mavae Home screens) to the coach.
- Show today's workout on the Mavae Home screen "Now" page; Coach Mavae voice cues during a workout (rest timer).
- Pull wger routines into the Hub; sync the wger nutrition diary into `FitnessDay.eaten_kcal`.
- Learn each person's patterns (best workout times, skipped days) once there are a few weeks of data.

### MILLITOP files changed for fitness (owner commits them)
`tmp_remote_dashboard/server/mavae-coach.mjs`, `mavae-coach.test.mjs`, `index.mjs`, `tools/web-deploy/deploy-web-app.ps1`, `tools/web-deploy/install-web-app.sh`, `tools/diagnose-wger.ps1`, `tools/build-mavae-health.ps1`, `mavae_health/` (pubspec, lib/main.dart, lib/sync.dart, README.md).

---

## 8. Mavae screen: devices, layouts, bell, full screen (Dec 5, 2026)

**What the owner asked for:**
- No more duplicate Mavae devices, and a way to delete them.
- Devices linked to the signed-in person, so their messages follow them.
- Flexible screens: they don't want cameras opening so early, and want every card arrangeable (✏️ pencil, Apple-style jiggle, then save as *their* layout for each screen).
- Album sound only on the Album page, with a mute.
- A 🔔 bell (not an envelope) with an action and a clear button for each item, plus Clear all.
- Enter and leave full screen.
- Fits any screen size, with no overlap or overflow.

**How it works now:**
- **Device identity** (`api_mavae_register`). A screen is recognised by, in order: its saved key, then the `mavae_device` cookie (httpOnly, 2 years), then a browser **fingerprint**.
  - The fingerprint is SHA-256 of the user agent (version numbers removed), platform, language, time zone, screen size, GPU renderer and a canvas sample.
  - The fingerprint is only used when the matching device is *offline* (`_offline_twin`), because two identical Surface Pros produce the same fingerprint.
  - The device row stores `fingerprint` and `agent` (e.g. "Edge on Windows · 2880×1920").
- **Tidying up** (shown in Settings on the Mavae screen):
  - `GET /api/mavae/devices/manage` flags duplicates: same fingerprint, or same name, where only screens that are offline get folded in. It also flags screens quiet for 30+ days.
  - `POST /api/mavae/devices/<key>/merge {into}` moves the duplicate's messages to the other device, then retires it.
  - `POST /api/mavae/devices/cleanup {keep, stale}` merges every duplicate group and, with `stale`, retires quiet screens.
  - `POST …/retire` removes one device.
  - All of these are admin only.
- **Messages to a person:**
  - Send with `to=person:<Name>`; it's stored with `MavaeMessage.to_member`. A copy goes to each device the person is signed in on now, or one copy with `device_id=0` if they're on none.
  - The poll returns the device's messages, plus everything addressed to the signed-in person, plus what they sent (`sent`).
  - Reading one copy marks the whole batch read.
- **Layouts:**
  - Per-person prefs: `layouts[mode] = [{id, w (1-3), h (1-2)}]`, `hidden_pages` and `cam_autoplay`, all cleaned in `_clean_prefs`.
  - Card ids live in `CARD_IDS` (server) and `CARDS` (in `templates/mavae.html`). Defaults are `DEFAULT_LAYOUT` in the template.
  - The scene is a CSS grid; `sizeCards()` picks 4, 3, 2 or 1 columns from the width and clamps spans. ✏️ Arrange: cards jiggle; drag to reorder (pointer events); ↔ ↕ resize; ✕ hide; "Add" brings cards back; Save calls `PUT /api/mavae/me`.
  - On the shared Administrator sign-in, the layout belongs to the family account.
- **Bell:**
  - `POST /api/mavae/notifications/<id>/clear`: a notification addressed to you is marked read; a household-wide one is hidden for you only (`MavaeNoticeDismissal`).
  - `POST /api/mavae/notifications/clear-all {device}` clears everything on your bell and marks this screen's messages read.
- **Album:** `static/js/family_album_player.js` won't play, advance, or unmute while its page is hidden or the tab is in the background. The 🔇/🔊 button is always visible.
- **Full screen:** ⛶ / 🗗 button in the top bar (Fullscreen API).
- **Responsive:**
  - The top bar moves the mode buttons to their own scrolling row below 1100px and hides button labels below 1640px.
  - The scene scrolls instead of overflowing. Clocks size to their card (container query units).
  - On phones, cameras stack one per row.
- **Tests:** `tests/test_mavae_devices.py` (new). The `register()` helper in `tests/test_mavae.py` now drops the device cookie, so each call is a new screen. **Not run in the sandbox** (no Flask-SQLAlchemy), so they run in the owner's deploy one-liner. Screens were checked in the harness: `/tmp/harness/mvmock.py` on port 5058.

---

## 9. Family wger, modern health profile, Mavae for Android (Dec 5–6, 2026)

- **Family wger**: an admin sets it up once and nobody else connects anything.
  - Model `FitnessHousehold` (address and encrypted admin key). `GET/POST /api/fitness/family-wger` takes `{action: save | connect_all | link_member | unlink_member}`.
  - `connect_all` creates each household member's wger account with `wger_client.register_user` (POST `/api/v2/register/` with the admin's key, which needs wger's "can add users via the API" flag) and stores each person's own key.
  - Usernames are the first name in lower case (`melody`, then `melody.hub` if taken).
  - Emails are the person's Hub email, or `<name>@homehub.local` if they have none.
  - Passwords are random and never shown; an admin can reset them in wger.
  - If wger returns no key, the Hub signs in once (`/api/v2/login/`) to get one.
  - UI: the Fitness page's ⚙️ Connect sheet, "👪 Family wger" (admins only).
  - `tools\setup-wger-family.ps1 -WgerUser <admin>` (MILLITOP repo) runs `manage.py add-user-rest` in the wger container.
  - **Still waiting:** the owner's `tools\diagnose-wger.ps1` output, to fix the unhealthy container and learn wger's port.
- **Health profile**: tap only.
  - Birthday and target date open the device calendar (`showPicker()` on a big button).
  - Height and weight use sliders with −/+ and live ft/in / lb readouts (stored as cm and kg).
  - Segmented choices for sex, units, experience, days and minutes.
  - Chips for equipment, sports, injuries and allergies, plus a free-text "other" box.
  - Safety questions have an "All no" button. The same fields are still saved to `/api/fitness/profile`.
- **Android app download**: an admin uploads `Mavae.apk` on the Fitness page (Connect sheet) via `POST /api/mavae/android`; it's stored in `uploads/apps/`, so no redeploy is needed.
  - Anyone signed in downloads it from `/download/mavae-android`; there's a QR code at `/download/mavae-android/qr.png`.
  - The Mavae app's menu has a "Get the Android app" link.
- **Mavae for Android** (MILLITOP `mavae_health/`; the app label is "Mavae"):
  - Two tabs. **Mavae** is a WebView of `/mavae/app` with a `MavaeAndroid` JavaScript channel. **Health** is the Health Connect sync.
  - Native code is in `mavae_health/android_src/MainActivity.kt`, copied in by the build script with the package name filled in. Its `mavae/device` MethodChannel handles: alarm, timer, call, sms (pre-filled; the person taps send), navigate, open_app, open_url, torch, volume, media, dnd, ring, battery, panel, and listen (Android speech recognition).
  - Hub side: `app/services/mavae_phone.py` parses phone commands when the chat `surface` is `android` and returns `{do: {kind: 'phone', action, …, say}}` with no model call. `mavae_app.html` passes that to `window.MavaeAndroid` and shows the phone's result.
  - Tests: `tests/test_mavae_phone.py` (36 cases, passing in the sandbox) and the android case in `tests/test_mavae_devices.py`.
  - **Not compiled yet**: no Flutter or Kotlin here. The owner's build output decides.

---

## 10. wger removed: Home Hub has its own exercise library (Dec 6, 2026)

**The owner's decision:** no separate fitness app. Everything lives in Home Hub. **This replaces the wger parts of sections 7 and 9.**

- Removed: `app/services/wger_client.py`, its tests, the `FitnessHousehold` model, `/api/fitness/family-wger`, the `wger_link`/`wger_unlink` settings actions, and the background copies of workouts and weigh-ins to wger. The old `wger_*` columns stay in the database unused (harmless).
- New `FitnessExercise` model and `app/services/exercise_library.py`:
  - `load_catalog(app)` reads the open catalog at `https://wger.de/api/v2/exerciseinfo/` (paged, English translation, language id 2): name, aliases, category, muscles, equipment, plain-text how-to, licence and author. It updates in place by `uuid`, so running it again never duplicates.
  - It downloads each main picture once to `uploads/exercises/` (https only, image types only, 3 MB max). Pictures are served by `/fitness/exercise-image/<id>` to signed-in people.
  - It starts by itself in the background the first time anyone searches while the library is empty. An admin can also run it from ⚙️ Connect → Exercise library. Progress: `GET /api/fitness/library`; reload: `POST` (admins).
  - `search()` matches every word against name, aliases, category, muscles and equipment, names that start with the search come first, and the 42 built-in exercises fill in (no duplicates). Search works before the library is loaded.
  - The exercise data is CC-BY-SA 4.0: the credit is shown in the builder, the Connect sheet and each exercise's how-to.
- Routines and logged sets now carry `ex_id` (the library id) instead of `wger_id`. The live logger shows "How to ›" (picture, steps, muscles) for library exercises via `GET /api/fitness/exercises/<id>`.
- The wger containers on millitop-host were repaired (`tools\fix-wger.ps1`, DB backup in `~/wger-backups/`) but are **no longer used** by Home Hub; the owner may shut them down. `tools\diagnose-wger.ps1`, `fix-wger.ps1` and `setup-wger-family.ps1` in the MILLITOP repo are no longer needed.
- Tests: `tests/test_fitness.py` (library load with a fake wger.de, search, pictures, admin-only reload, `ex_id`). Not run in the sandbox (no Flask-SQLAlchemy); the owner's deploy runs them.

---

## 11. Phone pairing without typing, and a sync history (Dec 6, 2026)

- **The bug:** with Supabase sign-in on, `reload_config_and_auth` (blueprints/auth.py) answers every `/api/...` request without a session with 401 *before* the endpoint runs, so the phone's sync code was never checked; the app showed "sync code is not valid". `public_endpoints` only covers non-API paths. Fixed by adding `/api/health-sync` and `/api/health-sync/report` to `public_api_paths`. **There is a second gate**: `enforce_module_permissions` in `app/__init__.py` also 401s signed-out `/api/` calls, and it is skipped when `TESTING` is on, so normal tests can't see it. Those paths and `/connect/mavae-phone` are exempted there too; `test_phone_sync_gets_past_every_sign_in_check` runs with `TESTING` off to cover it. Test: `test_phone_sync_gets_through_when_sign_in_is_required`.
- **Pairing, no typing:**
  - Fitness → ⚙️ Connect → "Show a pairing QR code": `watch_token` now returns `server`, `link` (`/connect/mavae-phone?server=&code=`) and `qr` (PNG data URI). The browser sends `origin` so the address is exactly what people use (Flask sees http behind the proxy; `_public_base()` otherwise guesses https for hostnames).
  - `/connect/mavae-phone` (public, `no-store`, `no-referrer`) opens the app with `intent://connect?…#Intent;scheme=mavae;package=net.millitop.mavae_health;end`.
  - In the app, Health → "Connect with Home Hub" loads `/fitness/connect-phone` in the Mavae tab (already signed in), which makes a code and posts `{action: 'health_link', server, code}` to the `MavaeAndroid` channel. The app saves it, switches to Health, asks for Health Connect, syncs, and turns on hourly sync.
  - App side: manifest intent-filter `mavae://connect`, `flutter_deeplinking_enabled=false`, `usesCleartextTraffic`; Kotlin keeps the pending link (`take_link`, `onNewIntent` → channel `link`) and reports `device_info`.
- **Sync history:** model `FitnessSyncLog` (time, member or empty, ok, kind `sync|report|pair`, HTTP status, reason, last 4 of the code, app version, phone model, IP, counts). Every sync attempt, unrecognised code, server error, and phone-side problem (`POST /api/health-sync/report`) is stored and written to the server log (`health-sync …`). Newest 2000 kept. `GET /api/fitness/sync-log`: your own lines, plus unrecognised ones for admins. Shown in ⚙️ Connect → "🧾 Sync history". The app also keeps its own log (Health → Sync log) and sends `X-Mavae-App` / `X-Mavae-Device`.
- App version 1.1.0 (`pubspec` 1.1.0+2): rebuild, upload in ⚙️ Connect, reinstall over the old one.

---

## 12. More health data, food, trainer reports, social, workout music (Dec 6, 2026)

**The owner's request:** as much data as possible; reports a personal trainer can read at a glance (metrics, food…); food tracking in the Mavae app (chat, barcode, search and favorites, meal photo); follow each other and share workouts, wins and gains inside and outside the app; MILLITOP TV music (Navidrome) with Mavae-made workout playlists in a pop-up, saved to each person's own account. Answers: all food options; family feed + share cards + public profile; each person signs in to Music once; trainer link + PDF + weekly email.

- **More health data** (`FitnessMeasure`, `app/services/fitness_measures.py`): one value per person/day/kind, metric. Kinds: body water, lean/muscle/bone mass, visceral fat, BMI, height, BMR, HRV, SpO₂, breathing rate, VO₂ max, blood pressure, glucose, temperature, sleep stages, water, floors, distance, total kcal, carbs/fat from other apps. `MEASURES` holds label, unit, believable range and group; `clean()` rejects unknown kinds and impossible values. The sync body gains `measures: [{date, kind, value}]`. The summary returns `vitals` (no body-composition values for kids); the page shows a "Body & vitals" card.
  - App: `sync.dart` reads each extra type on its own (`extraTypes`; only types `isDataTypeAvailable`), so a missing one never breaks the sync; manifest gains the Health Connect read permissions.
- **Food** (`FoodEntry`, `FoodSaved`, `app/blueprints/fitness_food.py`, `app/services/food_db.py`, `static/js/fitness_food.js`):
  - `food_db`: about 90 built-in foods plus `quick_parse("2 eggs and a slice of toast")`, and Open Food Facts search and barcode lookup (cached; Hub server needs internet).
  - Mavae reads text and photos through MILLITOP `POST /api/hub/mavae/food` (`mavae-food.mjs`; text with the usual model, photos with `MAVAE_VISION_MODEL`, default `qwen2.5vl:7b`, needs `ollama pull`). If MILLITOP is unreachable, text falls back to `quick_parse`; photos are kept and the person adds foods by search.
  - Routes: `GET/POST /api/fitness/food` (day, entries, totals, macro targets, recent, saved; `save_as`), `POST /api/fitness/food/<id>` (`qty` rescales, `meal`, `delete`), `/food/search`, `/food/barcode/<code>`, `/food/parse`, `/food/photo` (multipart; shrunk to 1280 px JPEG before Mavae sees it), `/food/saved` (save, log, delete), `/fitness/food-photo/<id>`.
  - Macro targets: protein from the profile, fat 30 % of kcal, carbs the rest. The summary's "eaten" uses Home Hub food logs when there are any, otherwise Health Connect nutrition.
  - Mavae chat: `chat_log()` in `_mavae_chat_core` logs "I had/ate…" (with "had", only when it names a food or meal) and answers with the day's total.
  - Android: Kotlin `scan_barcode` (Google code scanner, `play-services-code-scanner`, no camera permission), `take_photo` (camera via FileProvider `${applicationId}.mavae.files`) and `pick_photo`, each returning base64 JPEG (≤1600 px, upright). The page calls them through `window.MavaeBridge` (in `fitness_food.js`); in a browser it uses `BarcodeDetector` or a typed code, and a file input.
- **Trainer reports** (`app/blueprints/fitness_reports.py`, `templates/fitness_report.html`, `FitnessReportShare`): `build_report(member, days, include_food, include_health)` gives person, body (weights, body fat, composition), training (workouts, best lifts, plan, effort), activity and vitals, food (averages vs targets, adherence, daily table, top foods; kids: no calorie maths), goals and computed `highlights`. `/fitness/report?days=` (signed in, print → PDF), `/r/<token>` (public, `no-store`, counts views). `POST /api/fitness/reports {action: create | revoke | send | weekly | link}`; tokens stored as sha256 plus Fernet copy for the weekly email; `send_html_email` with highlights and the link; a background loop (`start_weekly_reports`) sends weekly ones hourly-checked.
- **Social** (`app/blueprints/fitness_social.py`, `static/js/fitness_social.js`, `app/services/share_card.py`, `templates/fitness_public.html`; models `FitnessFollow`, `FitnessPost`, `FitnessCheer`, `FitnessComment`; profile `auto_share`, `public_on`, `public_slug`, `public_bio`):
  - Workouts saved in Home Hub and fresh watch workouts (last 2 days) post to the family feed (`post_workout`), plus a 🏆 post for each new heaviest set (`new_records`); finished goals post too. `auto_share` turns this off.
  - Feed scopes following / family / mine; cheers (six emojis, tap again to undo), comments, visibility family / public / only me. Public gets a token: `/s/<token>` (Open Graph card for link previews), `/s/<token>/card.png`; going back to family clears the token.
  - Share cards are 1080 × 1350 PNGs drawn with Pillow (`/fitness/card/<id>.png`); the page uses the Web Share API with the image file, else downloads it.
  - Public profile `/p/<slug>` (+ RSS `/p/<slug>/feed.xml`) shows only public posts. Kids: never public, no weight posts.
  - Public paths `/r/`, `/p/`, `/s/` are exempted in both sign-in gates (see section 11).
- **Workout music** (`MemberMusic`, `app/services/music_client.py`, `app/blueprints/music.py`, `static/js/fitness_music.js`): Subsonic token auth (md5 of password + salt) to Navidrome (default `http://192.168.1.36:4533`, or `NAVIDROME_URL` / config `music.url`); each person's password Fernet-encrypted. Routes under `/api/music/…`: status, link, search, playlists (GET/POST), playlist/<id> (GET, POST replace or delete), album/<id>, curate, stream/<id> and cover/<id> (proxied with Range, so the browser never sees the password).
  - `curate()`: picks genres that fit the workout (`ENERGY`) from the server's genres, plus the vibe search and starred songs; at most 3 songs per artist; fills the session plus 5 minutes; warm-up → peak → cool-down by BPM when tags have it. Saved as "Curated by Mavae · …" (same prefix as MILLITOP TV).
  - Mavae chat: `chat_mix()` ("make me a 40 minute leg day playlist") builds and saves one.
  - UI: a pop-up (Mavae's mix, My playlists, Search) and a player bar with Media Session controls; also a 🎵 button in the workout logger.
- Tests: `tests/test_fitness_more.py` (not run here; the deploy runs it). Screenshots were checked with the harness (`/tmp/harness/fitmock2.py`, port 5059).
- App version 1.2.0 (`pubspec` 1.2.0+3).

---

## 13. Ticker, card details, music queue, Live TV (Dec 6, 2026)

- **Ticker** (`fitness.html` `paintTicker`, `fitness_detail.ticker()`): moved by `requestAnimationFrame` (a CSS animation stops when the device has reduce-motion / Windows "Animation effects" off). Items: built-in lines (`QUOTES` 50, `KID_QUOTES` 15, reshuffled daily), the family's lines (`FitnessQuote`), personal messages (`FitnessQuote.to_member`, 14 days, only on that person's ticker), family wins (others' `FitnessPost`s from 72 h), today's "scores" and wall photos. `GET/POST /api/fitness/quotes {text, author, to: everyone|me|<name>}` / `{delete}`.
- **Card details** (`GET /api/fitness/detail?metric=&days=`, `static/js/fitness_detail.js`): `steps, active, resting_hr, sleep (stages stack), protein, eaten, carbs, fat, burn (stack), week, streak, weight, m:<measure>, workout:<id>, goal:<id>`. Values come back in the person's units; kids get 404 for weight and calorie details. Every `[data-metric]` in `.fx` opens it.
- **Music queue**: the pop-up (now "Music & TV") has an **Up next** tab: now playing, reorder, remove, shuffle, clear, save as a playlist; songs everywhere have ⤴ play next and ＋ add to queue.
- **Live TV** (`app/blueprints/tv.py`, `TvChannelPick`; MILLITOP `hub-tv-routes.mjs`):
  - MILLITOP `POST /api/hub/tv/channels` (x-hub-key) reads every `live_tv_config:*:household` preference for the household, loads each source with `loadChannelsForSource` (now also keeps logos; exported from `live-tv-routes.mjs`) and returns channels with stream URLs, cached 15 min. Only the Hub server sees those URLs.
  - Hub: `GET /api/tv/channels?q=&group=` (search, categories, favorites, recent), `POST /api/tv/favorite`, `GET /api/tv/watch/<key>` → `{hls, ts, open_url}` (Xtream `.ts` also tried as `.m3u8`), `GET /api/tv/s?u=&s=`: an HMAC-signed relay (SECRET_KEY) that streams bytes and rewrites HLS playlists so every segment also goes through it. Private/loopback addresses are refused unless the household's channel list uses that host (a LAN tuner).
  - Browser: native HLS, else hls.js, else mpegts.js (both from cdn.jsdelivr.net, loaded on demand); "Open in MILLITOP TV" uses `/go/millitop?channel=`.
  - Not tested against a real provider from here: if a channel won't play, the relay logs and the button to open MILLITOP TV is the fallback.
  - A 404 "API route not found" from MILLITOP means MILLITOP hasn't been deployed with `hub-tv-routes.mjs`; the Hub now says so.

## 14. Exercise how-tos, equipment, Game Day scores (Dec 6, 2026)
- **How-to on every exercise**: plan and logger rows get 🎥 buttons (`howtoButtons`, supersets split on → + &) that open `detail('howto:<name>')`: the library match's demo video (`FitnessExercise.video_url`, imported from wger `videos`, main one first; admins press "Check for new exercises" to fill it), image, muscles, equipment, a YouTube search link that always works, and "Ask Coach Mavae".
- **Equipment in the profile** (step 1, required for adults): where they train (`workout_place`: home/gym/both/outside), home list (`equipment`) and gym list (`gym_equipment`), each with an "other" box. `equipment_text()` feeds Coach Mavae's context; the greeting asks when it's missing. MILLITOP `mavae-coach.mjs` plans only with listed equipment (needs a MILLITOP deploy).
- **🏆 Game Day row** under the ticker (`app/services/sports.py`, `app/blueprints/sports.py`, `static/js/fitness_sports.js`, `SportsFollow`):
  - ESPN's public site API (no key): `/{sport}/{league}/teams` (6 h cache) and `/scoreboard?dates=` (45 s cache) for today and yesterday in the viewer's time zone; a followed team missing from a (college) scoreboard falls back to its `/teams/{id}/schedule`.
  - Shows live games, today's games before start (time + TV channel), and finals up to ~a day old. Women's leagues first: WNBA, NWSL, NCAA women's basketball / volleyball / softball, WSL, UWCL; then NFL, NBA, MLB, NHL, MLS, college football, men's college basketball.
  - Routes: `GET /api/sports/leagues`, `GET /api/sports/teams?league=&q=`, `POST /api/sports/follow {league, team_id, follow}` (40 max), `GET /api/sports/scores?tz=<getTimezoneOffset>`. ⚙ opens the team picker; the row refreshes every minute and only scrolls when it overflows.
  - ESPN's feed is unofficial; if a league's shape changes it just shows no games rather than breaking the page.

## 15. STATUS NOW / OPEN WORK (updated Dec 6, 2026, 12:00 ET) — start here

**Deployed state (as far as we know):**
- Hub: master `d67a88c` (sections 10–14 plus the profile equipment fix). The owner was re-running the Hub deploy one-liner after one test failure that `d67a88c` fixed.
- MILLITOP: committed locally on the owner's PC as `f7434d0` on `feat/mavae-drive` (food reader, `hub-tv-routes.mjs`, logos in `live-tv-routes.mjs`, equipment rule in `mavae-coach.mjs`, Mavae Health app changes). **It could not be pushed from the agent's side** (the device VM's proxy blocks GitHub). The owner runs: `cd C:\clones\MILLITOPTV; git push origin feat/mavae-drive; ./tools/web-deploy/deploy-web-app.ps1`. Until that's deployed, Hub Live TV shows "MILLITOP TV needs its latest update" and the coach doesn't know about equipment.

**Owner's requests of Dec 6, 11:56 ET: done in §16 (keep the list for context).**
1. **Coach Mavae makes no workouts or plans ("it never loads") and custom workouts don't save.** Highest priority. Trace `/api/fitness/coach*` and plan routes in `app/blueprints/fitness.py` → MILLITOP `mavae-coach.mjs` (`/api/hub/mavae/coach`), and the custom workout save path in `templates/fitness.html` (`lgSave` / custom builder) → `/api/fitness/workouts`. Check the Hub container logs (`docker logs homehub-prod`) and MILLITOP dashboard logs for the real error.
2. **Scores look like scoreboards, not a second scrolling ticker.** Replace the scrolling 🏆 GAME DAY row with a static row of small scoreboard tiles (swipe/scroll sideways if there are many).
3. **Tap a live game → watch it.** Open the Music & TV pop-up on the TV tab, search the channel list for the game's broadcast names (`game.tv`, e.g. "ESPN2", "ION") and list every match so the viewer can switch between them.

See the sections below this one as they're added for what got finished.

## 16. Coach in the background, saved workouts on the plan card, scoreboards you can watch (Dec 6, 2026)
- **Why Coach Mavae "never loaded":** a whole plan from `qwen3:8b` (JSON, up to ~2,400 tokens, 2 tries) can take minutes. The Hub gave up at 150 s, MILLITOP's model at 180 s, and a web proxy may cut sooner, so the page sat on "…".
  - Now `POST /api/fitness/coach` starts a background thread (`_coach_call`), waits up to 20 s, and otherwise returns `{pending, job}`. The page polls `GET /api/fitness/coach/job/<id>` (also 20 s long-polls) for up to 7 minutes, showing "Building that for you… 42s". The Hub waits 330 s for MILLITOP. MILLITOP's coach model timeout is now 300 s (`index.mjs`: `createStudyModel({ timeoutMs: 300000 })`; needs a MILLITOP deploy).
  - Failures say why: MILLITOP 404 → "deploy MILLITOP", 401/503 → bridge key, timeout → "took longer than 5 minutes". Each is logged ("Coach Mavae: …"); successes log the time taken.
  - Jobs live in memory (`_COACH_JOBS`), fine with the default single gunicorn worker (`GUNICORN_WORKERS=1`). With more workers a poll can land on another worker and get "That answer is gone": move jobs to the DB then.
  - In tests (`TESTING`) the call runs inline because the in-memory SQLite is shared; set `COACH_THREADS=True` to test the thread path.
- **Custom workouts "not saving":** the save itself worked in a browser test, but saved workouts only appeared behind 📋 My workouts. They now show on the plan card (with ▶ Start), "Start today's workout" opens them when there's no plan, the builder checks name/exercises before sending and says where it saved. If the owner still sees a failure, the page now shows the server's real status, and fitness/sports/TV/music APIs return a JSON error with a `ref` that's in the Hub log (`app/__init__.py` `_fitness_api_error`).
- **Game Day is scoreboard tiles now**, not a second ticker (`.sboard` in `fitness.html`, `tile()` in `fitness_sports.js`; swipe sideways when there are many). Live tiles are buttons: they fire `fitness:action {what: 'watchgame', game: {title, league, channels}}`; `fitness_music.js` opens Live TV in game mode, calls `GET /api/tv/match?n=ESPN2&n=ION` (`match_broadcasts` in `tv.py`: aliases like Prime Video→Prime, FS1→Fox Sports 1, region/quality tags stripped, short names matched on whole words) and plays the best match, listing every other matching channel to switch to.

## 17. Requests of Dec 6, 15:31 ET (all done in §18)
Owner deployed §16. Open requests, in the order being worked:
1. **Coach Mavae answers "Something went wrong on my side."** That text comes only from the catch-all in `_coach_call` (fitness.py), so the background thread raises. The Hub log line is "Coach Mavae job failed" with the traceback. Suspect: code inside the thread that needs a request context (`session`, `request`, `g`, `_viewer()`) via `_save_coach_output` or `mavae_conversations.save_exchange`.
2. **Picture-in-picture for Live TV**, so you can watch while working out: browser PiP button, and ideally the player docks into the dashboard (cards flow around it). A simple PiP window is acceptable.
3. **VOD (movies/series) from MILLITOP** in the same pop-up, with series nested show → season → episode.
4. **Video playlists from MILLITOP** brought over, with shuffle for playlists and for a TV show's episodes.
5. **Watch a game → one region only:** network channels (CBS, ABC, NBC, FOX, CW, PBS) should match the Cleveland, OH affiliates (WOIO CBS 19, WEWS ABC 5, WKYC NBC 3, WJW FOX 8, WUAB/CW 43, WVIZ PBS 25), not every city's.

## 18. Coach thread fix, TV: movies, shows, playlists, picture-in-picture, dock, Cleveland (Dec 6, 2026)
- **Coach "Something went wrong on my side":** `_who()` calls `is_admin_name`, which reads the session, inside the background thread, so every request raised. Now `_who(member)` is computed in the request and passed in, and `_coach_call` runs under `app.test_request_context()` as a safety net. `test_coach_answers_from_the_background_thread` runs the real thread path (`COACH_THREADS=True`). Commit `eca2c2c`.
- **TV moved to `static/js/fitness_tv.js`** (`fitness_music.js` only hosts the pop-up: `tab('tv')` → `FitnessTV.pane()`, closing → `FitnessTV.leave()`, music play → `FitnessTV.pause()`; it exposes `window.FitnessMusic = {open, close, pause}`).
  - Modes: 📡 Live (search, categories, ⭐ favorites, recent, 🏆 game mode), 🎬 Movies, 📺 Shows (show → season chips → episodes; ▶ play from S1E1 / 🔀 shuffle show; tapping an episode queues the rest of that season), 🔀 Playlists (▶ play / 🔀 shuffle; a show inside a playlist expands to all its episodes).
  - One persistent `<video>` (`box`) moves between the pop-up slot (`#tvSlot`) and the dock; moving a playing media element keeps it playing. Queue: ⏮ ⏭, auto-next on `ended`, "Up next" line.
  - **Dock**: closing the pop-up (or 📌) while playing puts the player in `.tv-dock`. Wide screens: `.fx.tv-docked` becomes a 2-column grid with the dock sticky in column 2 (hero/2-col grids stack, stats go 3-wide). ≤1000px: `.tv-dock.float`, fixed bottom-left on `<body>`. ⤢ reopens the pop-up. **⧉** = `video.requestPictureInPicture()` (Chrome/Edge/Safari; Firefox has its own overlay button); switching browser tabs while docked auto-enters PiP.
- **Hub API (`app/blueprints/tv.py`)**: `GET /api/tv/vod?kind=movies|shows&q=&group=`, `GET /api/tv/show/<key>` (inline M3U seasons, or Xtream episodes fetched via MILLITOP and cached 30 min in `_SERIES`), `GET /api/tv/playlists` (5 min cache; channel items matched to live channels by source + id, series items to shows by title, unplayable items dropped). `GET /api/tv/watch/<key>` now plays any key (channels, `_VOD['by_key']`, `_PLAYLISTS['by_key']`); movie/episode files (`.mp4 .mkv .m4v .webm .mov .avi`) come back as `file` (a relay URL; the relay passes Range so seeking works). Browsers can't play most MKV: the page says so and offers ↗ MILLITOP TV. Relay host allow-list = channel + VOD + playlist hosts.
- **Cleveland for networks** (`LOCAL_MARKET`, `LOCAL_STATIONS` in `tv.py`): CBS → WOIO 19, ABC → WEWS 5, NBC → WKYC 3, FOX → WJW 8, CW → WUAB 43 / WBNX 55, PBS → WVIZ 25. Matched by call sign or "<network> … Cleveland"; if the list has no Cleveland station, only plain national feeds ("CBS", "US: FOX HD"), never another city's. Change `LOCAL_MARKET`/`LOCAL_STATIONS` to move markets.
- **MILLITOP** (`hub-tv-routes-vod.mjs` + tests, routes in `hub-tv-routes.mjs`, `live-tv-routes.mjs` exports `fetchJson fetchText normalizeUrl parseM3uChannels`; deploy list updated): `POST /api/hub/tv/vod` (M3U `m3uMoviesUrl` + `m3uSeriesUrls` pages grouped by "S01E02"/"1x02"; Xtream `get_vod_streams`/`get_series`; cached 30 min), `POST /api/hub/tv/series {sid, series_id}` (Xtream `get_series_info`), `POST /api/hub/tv/playlists` (each profile's `profileState.playlists` + `globalPlaylists`, video items only, with profile names). Needs a MILLITOP deploy.

## 19. Requests of Dec 6, 16:07 ET (built in §20)
Owner feedback with a screenshot of the workout logger: a warm-up "Light Walking 5 × 5 minutes" shown as 5 sets of reps/lb boxes, and plain 3 × 10 rows with no guidance. Requests:
1. **Richer programs and workouts**: real coaching detail per exercise (cues, tempo, rest, how hard, why), warm-up/cardio logged as time/distance not reps×lb.
2. **Show where the program is going**: phases/weeks on a timeline, where the workouts change and why, and a dot-and-line projection toward the program's goal.
3. **Fix the Goals section.**
4. **Coach Mavae as an actual personal trainer**: active guidance before, during and after workouts, check-ins, adjustments; not just a chat box.
5. **Orangetheory elements + best-trainer tactics** (heart-rate zones / splat-style points, base-push-all-out intervals, progressive overload, RPE, deloads).
6. **Treadmill workouts like iFit** for a **ProForm 705 CST**: video plus automatic speed and incline changes. Owner pointed to https://github.com/ianchi/ifit.
Plan: research the library and the treadmill's connectivity, then a mockup for the owner to approve before building (the scope is large and hard to redo).
- **Mockup for approval** (Dec 6, 16:15 ET): https://claude.ai/artifact/Cy6Auc8AE4f4frNSSFXYFw (Design canvas, 4 boards: program roadmap with phase bands and goal projection, guided session with HR zones / RPE / cues / timed warm-up, treadmill player, goals). Build waits on the owner's approval.
- **Treadmill facts:** ProForm 705 CST (PFTL80916): 0–12 mph, 0–12% incline, iFit Bluetooth (BLE), so an app can take over speed and incline. `ianchi/ifit` is a Python BLE client for iFit's own protocol plus an FTMS relay (credits zwifit and qdomyos-zwift's activation codes); Bluetooth means the controller must sit near the treadmill. Options: (a) Web Bluetooth from Chrome on a laptop/Android tablet at the treadmill, porting the iFit BLE protocol to JS (no iPhone/iPad: Safari has no Web Bluetooth); (b) a small bridge (Raspberry Pi or a PC near the treadmill) running `ianchi/ifit`, which the Hub drives over the LAN. Waiting on the owner's choice.

## 20. Coach Mavae as a personal trainer, program roadmap, goals, treadmill (Dec 6, 2026)
Owner approved the mockup (https://claude.ai/artifact/Cy6Auc8AE4f4frNSSFXYFw) with one change: say **"Target Zone"**, never "orange zone" (Orangetheory's term). Pace names are **Steady / Push / Sprint** for the same reason. Owner will use **Chrome on an Android tablet or laptop** at the treadmill; wants scenic routes, TV/movies and a coach-only view; **voice on by default**.
- **Rules** (`app/services/training.py`, pure functions): OPT phases in 4-week blocks with a deload after 8 weeks (`program_blocks`), double progression with the "why" (`progression`), bodyweight ladders (`LADDERS`, `ladder_step`), timed blocks for warm-up, cardio and holds (`classify`: fixes "Light walking 5 × 5 minutes" logged as reps), cue library (`CUES`; a plan's own `cues` win), HR zones (Tanaka max HR; Target Zone = 80%+, 12-minute goal), readiness from sleep and resting HR vs a 4-week baseline, goal projection (least squares over 6 weeks, `projection`, `milestones`), treadmill workouts as segments scaled to paces (`treadmill_workouts`), and `learn_paces` from the user's speed overrides.
- **Routes** (`app/blueprints/fitness_trainer.py`): `GET /api/fitness/roadmap` (blocks with dates and status, this week's days with changes, goal line, readiness, rule-based weekly check-in), `POST /api/fitness/session` (blocks with cues, targets, media, easier/harder, zones; readiness "easy" drops a set and caps RPE 6), `POST /api/fitness/debrief` (effort, energy, pain → recap and "next time"; stored in `FitnessWorkout.debrief_json`), `GET /api/fitness/goals/overview` (main goal, milestones, habits: workouts/week, protein, sleep 7h+, steps, plus a tip on the weakest), `GET /api/fitness/treadmill`, `POST …/treadmill/paces`, `POST …/treadmill/scenic` (YouTube ids only), `POST …/treadmill/done` (logs the workout, learns paces, stores 1-mile tests). New model `FitnessTreadmill`; new columns `fitness_workout.zone_min`, `.debrief_json`; workout POST takes per-set `rpe`, `seconds`, `distance_mi`, and `zone_min`/`avg_hr`/`max_hr`/`distance_mi`.
- **Coach context**: `_trainer_context` adds the program week/phase/changes, goal line, readiness and last debrief; MILLITOP `mavae-coach.mjs` prints them and has a "be their personal trainer" rule. Its plan schema now has per-exercise `cues`, time-based warm-ups ("5 min", never 5 × 5), and `kind: "treadmill"` days naming a library workout. (MILLITOP deploy needed.)
- **Front end**: `static/js/fitness_trainer.js`: roadmap card `#roadmapCard` (SVG goal chart with phase bands, projection dash and goal dot; phase cards; this week; check-in with "How I feel / Something hurts / What's next" → coach), goals overview `#goalOverview`, and the **guided session** (`window.FitnessSession.open`, used by `openLogger` unless `w.classic`): timed blocks with countdown, sets with reps / weight / RPE 5–10, a rest bar with the next cue, Easier/Harder (ladder or ±10%), a Bluetooth HR strap for live zones and Target Zone minutes, Mavae's lines spoken through `window.Mavae.say` (new in `mavae.js`, uses `/api/mavae/speech` with a female browser-voice fallback), then a 3-question debrief. `window.FitnessVoice` holds the on/off setting (localStorage `fx-voice`).
- **Treadmill**: `static/js/ifit_ble.js` is a Web Bluetooth port of ianchi/ifit's protocol (MIT; credited in the file): service `00001533-1412-efde-1523-785feabcd123`, framing, bitmaps, ENABLE with activation codes (the two 705 CST codes first; the working one is saved in localStorage `ifit-code`), `setSpeed(mph)`, `setIncline`, `pause()` (Mode 3), polling every 2 s. A US console reports "Kph" in mph (detected from Max 12 and Metric false). It **never starts the belt**: the user starts it on the console with the safety key. Byte output verified against the Python library; `tests/js/ifit_ble_sim.js` (run by `tests/test_ifit_ble_js.py` when node exists) drives a simulated 705 CST. **Untested on the real treadmill**: if the console reports kph, or ENABLE is refused, look here first. `static/js/fitness_treadmill.js`: card `#treadCard` (library with profile sparklines, paces form, mile-test history) and the player (scenic YouTube embed / TV via `FitnessTV.mount` / coach-only; overlays; 10-second spoken warning before each change; manual mode tells you what to press; overrides feed `learn_paces`; HR cruise nudges speed ±0.1 every 20 s to hold zone 3; mile test stops at 1.0 mi).

## 21. Treadmill unlock fix (Dec 6, 2026, 20:30 ET)
First real test: Chrome found and connected to the 705 CST, but "didn't accept any activation code". Differences from ianchi/ifit fixed in `ifit_ble.js`:
- The start-up conversation now matches `_initialize_equipment`: EQUIPMENT_INFORMATION, then SUPPORTED_CAPABILITIES (0x80) and SUPPORTED_COMMANDS (0x88), then EQUIPMENT_REFERENCE / FIRMWARE / SERIAL (0x82/0x84/0x95, payload 00 00), then the limits, then ENABLE.
- All 45 codes from `codes.csv` are tried (both 705 CST codes first, then other ProForm CSTs), not 5. A timeout waits 1.5 s before the next code so a late answer can't spoil it, and the reply clock starts after the request is fully sent.
- If no code is accepted it stays connected **read-only** (live speed, incline, pulse; Mavae says what to press) instead of failing, and shows "Connection details" with a Copy button. The same text goes to the Hub log via `POST /api/fitness/treadmill/diag` ("Treadmill connect for … (control NO)"): look there for the console's reference number, firmware and each code's answer.
- If it still refuses: compare the reference/firmware with qdomyos-zwift's iFit models; the console may need a code that isn't in the list.
- **Why the fix didn't show up (Dec 6, 22:20):** the PWA service worker (`/sw.js`, `app/blueprints/__init__.py`) served same-origin files stale-while-revalidate, and its cache name never changed (`SW_CACHE_VERSION` is "dev" in the Docker image, no `.git` in the deploy), so browsers kept running old scripts after deploys. Now: scripts and styles are network-first; a "dev"/default version gets the server start time appended (`_STARTED`), so every deploy makes a new cache and deletes the old one; and the Fitness page loads its scripts through `asset_url()` (a Jinja global in `app/__init__.py`: `/static/...?v=<sha1 of the file>`). Use `asset_url` for new scripts.

## 22. The 705 CST needs its own activation code (Dec 6, 22:30 ET)
The owner's diagnostics: device `I_TL`, equipment 4, firmware `0.1.12132015.2155` (a 2015 console), reference `…640001c782010068b9050092…`, limits 0–12% and MaxKph 19.31 with Metric false (so it reports **real km/h**: the code's km/h branch applies, not the mph guess). Every one of the 45 codes got **status 4** on ENABLE. Per ianchi/ifit's ACTIVATION_DISCOVERY.md the code is whatever the manufacturer's app sends, captured by a BLE proxy (`ifit discover-activation <ble-code>`, needs `bless`; Linux/macOS).
Plan in use: capture it with **Android's Bluetooth HCI snoop log** while the iFit app connects, then pull the ENABLE (0x90) request out of `btsnoop_hci.log` (the payload is the 36 bytes after `02 04 02 <len> <equip> <len> 90`, spread over 20-byte writes `fe 02 <total> <n>` / `00 12 …` / `ff <len> …` to handle 0x0d … characteristic `…1534…`).
Built: `POST /api/fitness/treadmill/code` saves a 72-hex code Fernet-encrypted (`FitnessTreadmill.activation_code_enc`), `GET /api/fitness/treadmill` returns it to that member, `IFitTreadmill.connect(log, {codes})` tries it first; the read-only box has a paste field. Also: if every code fails, the driver tries a harmless write (incline target = current) in case the console needs no code.
- **Captured (Dec 6, 22:55):** the iFit app's ENABLE for the owner's 705 CST, from the tablet's HCI snoop log in a bug report (`FS/data/log/bt/btsnoop_hci.log` on this Samsung Galaxy Tab S9, not `FS/data/misc/bluetooth/logs/`): `0400582cf2ce9c784e2af0d4ba9674705622081ce2feccc8dedaa0a4aaa6a4e060020000`; the console answered status 2. It is now first in `CODES` in `ifit_ble.js`. The app used the same start-up order we do (0x81, 0x80, 0x88, 0x82, 0x84, 0x90, then 0x02 write-and-reads). Parsing recipe: btsnoop datalink 1002 (H4), ACL → L2CAP CID 4 → ATT 0x52/0x12 writes to handle 14 hold the 20-byte iFit chunks; reassemble from `fe 02 <len> <n>` to the `ff` chunk.

## 23. Idea: a Workouts channel in MILLITOP TV (mockup only, Dec 6, 23:10 ET)
Treadmill control works with the captured code (owner confirmed). Owner asked about a MILLITOP TV "workout channel". Mockup: same canvas, page "MILLITOP TV" (TvHome, TvTreadmill, TvStrength, 1920×1080, MILLITOP theme #0B0C1F / #15172E / #8B5CF6). Shape of a build, if approved: MILLITOP's Hub bridge gains read routes for the roadmap/session/treadmill library (Hub already has them: /api/fitness/roadmap, /session, /treadmill) and write-back of sets/runs; the Flutter TV app gets a Workouts section, a D-pad session player, and a BLE treadmill driver (port of `ifit_ble.js` with flutter_blue_plus, same activation code from `/api/fitness/treadmill`) so the TV box drives the 705 CST; the tablet becomes optional. Nothing built yet.

## 24. In-app exercise how-tos + MILLITOP TV Game Day (Dec 2026)

**How-tos (Hub, commit bba20d8).** No YouTube links anywhere: `app/services/exercise_howto.py` matches an exercise name to
free-exercise-db (public domain, `app/data/free_exercise_db.json`, licence in `FREE_EXERCISE_DB_LICENSE.md`) and the detail
sheet / guided session show crossfading start/finish photos, numbered steps, cues and a "Read it to me" button. Photos are
fetched once from raw.githubusercontent.com and cached by `/fitness/howto-image/<id>/<n>`. Works with a D-pad (no external app).

**Game Day on MILLITOP TV (same teams/scores as the Fitness scoreboards).**
- Hub: `app/blueprints/sports_bridge.py` — `POST /api/bridge/sports {name, action: scores|leagues|teams|follow, tz, ...}`,
  keyed with `x-hub-key` (drive_bridge `_keyed`), answered before the sign-in gate. The TV profile name is matched to a
  FamilyMember (exact name, else a unique first name). Test: `test_sports_bridge_for_millitop_tv`.
- MILLITOP server: `server/hub-tv-routes-sports.mjs` — `POST /api/device/sports` (Bearer mtv_ device credential), only for
  `HOME_HOUSEHOLD` (app-access.mjs); scores cached 45 s per name+tz; forwards to `HOMEHUB_PUBLIC_URL`. Test file alongside (3 pass).
  Registered in `index.mjs`; in the deploy list.
- Flutter: `lib/services/sports_service.dart` (models, calls, and `matchBroadcasts` — a Dart port of tv.py's matcher with the
  Cleveland, OH stations), `lib/widgets/sports_scoreboards.dart` (home-screen "Game Day" strip, focusable tiles, refresh 60 s,
  hidden when the profile follows no teams or the household has no Hub), `lib/screens/sports_schedule_screen.dart` (Live, Coming
  up, Final + "My teams" picker). Home (`main.dart` `_LauncherState`): strip under the search bar in TV and non-TV layouts;
  OK on a game opens `LiveTvScreen(sportsGame:)`, which matches channels after loading and lists the options. Live TV app bar
  has a "Sports schedule" button (`_openSportsSchedule`, `_channelForGame`). `/api/device/sports` added to `postDevice`'s allowlist.
- Not compiled here (no Flutter SDK in the agent's shells): the user builds the app.

## 25. YouTube form videos inside the how-to (Dec 6, 23:55 ET)

User wants real videos, just without leaving the app. `app/services/howto_video.py` + `app/blueprints/fitness_videos.py`:
- `FitnessHowtoVideo` (one row per normalised exercise name, shared by the family): chosen video, title/channel, runners-up.
- First open of a how-to searches YouTube Data API v3 (`safeSearch=strict`, `videoEmbeddable=true`, 6 results, 100 quota
  units) and saves the result; misses retry after 7 days; API errors aren't saved. Later opens are free.
- Key: `YOUTUBE_API_KEY` env, else an admin pastes it into the how-to sheet → `FitnessSecret` (Fernet, `_chat_cipher`).
  `GET/POST /api/fitness/youtube-key` (admin only) returns only `{configured, from_env}`, never the key.
- `GET /api/fitness/howto-video?name=`; `POST {name, url}` (paste your own link, any family member), `{another:true}` (next
  saved result, cycles), `{clear:true}` (forget + search again).
- Played with the regular `youtube.com/embed` player + `origin` + `referrerpolicy=strict-origin-when-cross-origin` (nocookie triggered "confirm you are not a bot") (muted autoplay in the sheet; in the guided session the video is found when "How to
  do it" is opened). Photos and steps still show when there's no video. Test: `test_youtube_howto_videos_play_in_the_app`.

## 26. Piped for how-to videos + Headlines desks with an in-app reader (Dec 7, 2026)

**Piped.** YouTube's embedded player kept asking "Sign in to confirm you're not a bot". Now each video asks
`GET /api/fitness/howto-video/play?id=` first: when a Piped API is set (env `PIPED_API_URL`, or an admin's "⚙ Video source"
in the how-to sheet → `FitnessSecret 'piped_api'`, via `POST /api/fitness/youtube-key {piped}`), the Hub picks a muxed
(picture+sound) stream ≤720p from `{api}/streams/{id}` (cached 1 h, failures 5 min) and the page plays it in a `<video>`;
on any error it falls back to YouTube's player. With Piped set and no YouTube key, the first lookup searches Piped
(`{api}/search?filter=videos`, Shorts skipped). Public Piped servers are mostly blocked by YouTube; self-hosting at home
(residential IP) is the reliable option — not done yet. Test: `test_piped_finds_and_streams_videos_without_youtubes_player`.

**Headlines (Mavae home screen).** `app/services/news.py`: desks Top news (NPR, BBC, PBS NewsHour, Guardian US, CBS, NBC),
Pop culture (Variety, THR, Vulture, BBC Culture), Tech (Verge, Ars, Engadget, TechCrunch), Kitchen & home (Budget Bytes,
Smitten Kitchen, The Kitchn, Apartment Therapy, Bon Appétit). RSS + Atom with image, summary, author. User asked: no
Republican / MAGA / conservative-aligned outlets — `news.BLOCKED` drops them from defaults, config (`news_desks`,
`news_feeds`, `HOMEHUB_NEWS_FEEDS`) and links. Outlets are interleaved so one can't fill a desk.
Routes (mavae_home.py): `/api/mavae/news` → `{desks, headlines}` (feeds in parallel, 15-min cache per desk);
`/api/mavae/news/read?id=` reads a story's text with BeautifulSoup — only stories currently on a desk, public hosts only,
30-min cache; empty when the site won't share it (the page then shows the summary + a link). `/api/mavae/news/check`
(admin) lists each feed's status — run it after deploying; some default feed URLs weren't verified from here.
Card (templates/mavae.html): tabs + horizontal swipe (scroll-snap), auto-advances every 20 s and loops, pauses a minute
after a touch; tapping opens the reader sheet with "Next story". Test: `test_headline_desks_mix_outlets_skip_blocked_ones_and_open_in_the_reader`.

## 27. Piped self-hosted on mfin-225 (Dec 7, 2026, evening)

Four containers added to `docker-compose.prod.yml`: `piped-db` (postgres:16-alpine, named volume `piped-db`),
`piped-backend` (1337kavin/piped), `piped-proxy` (1337kavin/piped-proxy), `bg-helper` (1337kavin/bg-helper-server, PoTokens).
**No ports published** — Home Hub reaches them on the Compose network (`PIPED_API_URL=http://piped-backend:8080` is set for
the homehub service) and relays the video: `/fitness/howto-stream/<vid>` (Range/seek passthrough, signed-in only; `?poster=1`
for the thumbnail). Stream/poster URLs that are http or have a dotless host are treated as internal (`howto_video._internal`)
and never sent to the browser. Settings: `piped/config.template.properties` → `piped/config.properties` (gitignored) by
`scripts/piped-setup.sh`, which makes `PIPED_DB_PASSWORD` in .env once (never printed). `deploy-225.ps1` runs that script and
`docker compose pull` for the three Piped images on every deploy (Piped only ships :latest). Piped's backend is Java:
expect ~0.5–1 GB RAM. Check after deploy: `docker logs homehub-piped --tail 50`.
Test: `test_home_piped_is_passed_through_home_hub`.

## 28. Tennis in Game Day (Dec 7, 2026)

`sports.LEAGUES` gains `wta` ('WTA Tennis', women's group) and `atp`. `sports.TENNIS` = both: you follow **players**.
`players()` reads ESPN `tennis/<tour>/rankings` (id = athlete id = the competitor id in scoreboards; logo = headshot or flag;
`rank`, `country`). `scoreboard()` for tennis walks `events[].groupings[]` (singles only) → `_tennis()` matches with set
scores (`_sets`, tiebreaks as superscripts), label "Tournament · Round", broadcasts as TV. `team_schedule()` is skipped for
tennis. Leagues payloads (Fitness + TV bridge) carry `players: true`; the Fitness picker says "players" and shows ranks; the
TV picker shows "Ranked #n". Doubles aren't followed (ESPN gives team ids there).
Test: `test_tennis_players_and_their_matches`. MILLITOP: SportsLeague.players, SportsPick.rank, tile label ellipsis.

Follow limits removed (Dec 7, user request): any number of teams/players, Fitness and TV; pickers list every team/ranked player. games_for looks up off-scoreboard teams in parallel (8 at a time).

## 29. Mavae app avatar + app menu (from another session, merged Dec 8, 2026)

`templates/mavae_app.html`: round profile button (`#meBtn`) top right with a menu → `/go/millitop`, `/` (Family Hub),
`/go/drive` (existing one-time Supabase sign-in links; PIN-only members get the other app's normal login). Picture from
`GET /api/mavae/avatar` (mavae.py): MILLITOP's `/api/hub/avatar` via `_ears_call` (5-min cache, PNG data URL only),
else the Home Hub member avatar, else the initial. **It was first written as `/api/mavae/me` with function `api_mavae_me`,
which clashes with mavae_home's settings route (same URL, same endpoint name → Flask refuses to start). Renamed.**
Needs the MILLITOP dashboard's `/api/hub/avatar` (hub-mavae-routes.mjs) deployed first. Tests: `tests/test_mavae_me.py`.

## 30. Outage Dec 8, 2026 (Bad Gateway) — plaid-python
Rebuilding the image installed a new plaid-python (unpinned) whose imports fail; `plaid_service.init_app` used `Configuration`
anyway (the ImportError guard only set PLAID_AVAILABLE) → NameError → gunicorn "Worker failed to boot". Fix: any import
error disables Plaid with `[PLAID] library could not be loaded (...)` in the log, Home Hub keeps running. TODO: read that
log line and pin plaid-python in requirements.txt to a version that imports. Test: tests/test_plaid_startup.py.
Follow-up (user): Plaid is not used — plaid-python removed from requirements and init_app no longer called; money pages show banking as not connected.

## 31. Video messages + live video calls in Mavae (Dec 8, 2026)

**Video messages (≤ 3 min).** `MavaeMessage.video_filename/video_seconds` (ensure_column). `POST /api/mavae/messages`
accepts `video` (webm/mp4/mov/mkv, ≤ 40 MB, `video_seconds` ≤ 180) next to `audio`/`text`; stored with the voice clips
(uploads/mavae, `v…` names); `GET /api/mavae/video/<file>` (home_screen permission, Range/seek). `static/js/mavae_video.js`:
`MavaeVideo.record()` (full-screen recorder: preview, 3:00 countdown + auto-stop, review/retake, front/back flip; ~0.8 Mbps
so 3 min ≈ 20 MB) and `MavaeVideo.play(url, title)`. Used on the home screen (Messages → Send "🎥 Record video"; inbox
"▶ Watch"; the arrival card plays it, muted-autoplay fallback) and on /mavae/send. A 413 on upload means the reverse
proxy's body-size limit is below ~25 MB.
**Live calls.** `static/js/family_call.js` speaks Family Hub's existing call protocol (base.html: /api/calls/session/start,
/signal offer|answer|ice|reject|end, /signals polling; shares the `homehub:lastCallSignalId:<member>` cursor), so Mavae and
Family Hub ring each other. `FamilyCall.init({me})` listens (home screen follows whoever is signed in on it; Mavae app;
/mavae/send); `FamilyCall.call(name)` rings. Ring tone, Answer focused by default (remote OK never declines), mute / camera /
hang up, busy → reject, 45 s no-answer. New `GET /api/calls/ice` (signed in) returns `_webrtc_ice_servers()`.
Entry points: home screen Messages → "📹 Video call" + 📹 on inbox rows; /mavae/send#call; Mavae app menu link.
Checked in headless Chrome with a fake camera: record → blob; A calls B → ring → answer → connected both ways → hang up.
Pre-existing, unchanged: /api/calls/* trust the `sender`/`member` the browser sends.
Tests: `test_video_messages_up_to_three_minutes`, `test_video_calls_get_their_servers_only_when_signed_in`.

## 32. Calls: signed-in person only, ring by push, Video call next to Message/Memo (Dec 8, 2026 evening)

- `/api/calls/session/start|signal|signals` (communication.py) use `session['current_member']` (`_call_member`); the
  page's `caller`/`sender`/`member` are ignored (signals for another `member` → empty list). A call's two people come from
  its first signal (`_call_parties`); anyone else signalling into it → 403. Family Hub's own pages already keep
  localStorage `username` = the session (synced from /api/current-member; switching goes through /api/member-login),
  and the Mavae "Who's here?" switch signs in too, so nothing on those pages changed.
- Ringing without an open page: first `offer` → `_ring()` → `web_push.dispatch_call_push_async(callee, {kind:'call',
  sticky, tag:'call-<sid>', url:'/messages'})` → the callee's own push subscriptions (if browser notifications + the
  `video_call` event are on) + Mavae screens they're signed in on (seen < 10 min). TTL 60 s, `Urgency: high`.
  Caller `end` before any answer/reject → same tag replaced by "📹 Missed call from X" + an in-app `video_call` notice.
  sw.js: `kind:'call'` shows a sticky, vibrating alert only when no Home Hub/Mavae page is visible (an open page rings itself).
  Not covered: the MILLITOP TV app (it has no web push).
- Home screen Messages → Send and /mavae/send: "📹 Video call" is the third choice after 💬 Message / 📌 Memo (shows the
  family to call instead of the form); `/mavae/send#call` opens on it. The separate call panel/card is gone.
- Known, not changed: text chat (`/api/messages/*`) still trusts `sender`/`member` from the page.
Tests: `tests/test_calls.py`.

## 33. Group calls on one engine + Hub notifications and calls in MILLITOP TV (Dec 8, 2026, night)

**Rooms (Hub).** `models.FamilyCallRoom`, `services/call_rooms.py`, `blueprints/call_rooms.py`. Every call — 1:1 or group,
`kind` video|voice — is a room: `POST /api/calls/rooms {invite, kind}` (caller auto-joins; each invitee gets an `invite`
signal + push ring), `/api/calls/rooms/<room>/join|heartbeat|leave|decline|invite|signal`, `GET /api/calls/family`.
Whoever joins offers to everyone already in (no glare); pair signals offer/answer/ice/end are FamilyCallSignal rows with
session_id = room id (`room_…`), only between the room's people. Heartbeat every 5 s, stale after 25 s; the room ends when
the last person leaves (or everyone invited declines) → `room-end` to non-answerers + missed-call push/notice. MAX 6 people.
`/api/calls/signals` skips the old "resolved session" filter for rooms and uses `call_rooms.pending_for` (invites expire
after 60 s / when answered, declined or over). Old pair endpoints (`/api/calls/session/start`, `/signal`) still exist.
**Engine (pages).** `static/js/family_call.js` rewritten: rooms, grid, voice calls, "Audio only" answer, ➕ Add someone,
busy → decline, `FamilyCall.pick()` family picker. Family Hub: base.html's inline call engine + call modal removed; it loads
family_call.js and calls `FamilyCall.init({me})`; `window.HomeHubRealtimeComms.startOutgoingCall` now goes to the shared
engine (messages.html keeps its old code but never runs it). Messages header: Voice call, Video chat, 👥 Group call.
Mavae Send (home screen + /mavae/send): Video call mode = multi-select people → 📹 Video / 📞 Voice.
Checked in headless Chrome (fake cameras, stand-in server): 3-way call with a late joiner and a leaver; voice call.
**TV bridge.** `POST /api/bridge/calls {name, action}` (x-hub-key, before the sign-in gate; person = sports_bridge._member):
poll (call signals for rooms + new AppNotifications for them or everyone; first look without `after_note` only starts the
cursor; 30-min window, unread), family, ice, create/join/heartbeat/leave/decline/invite/signal, note_read.
**MILLITOP (feat/mavae-drive 4c31bcc + 1 fix).** Dashboard `server/hub-tv-routes-calls.mjs` → `/api/device/hub-calls`
(device credential, HOME_HOUSEHOLD only, forwards with the bridge key; tests pass). Flutter: `lib/services/hub_calls.dart`
(polls every 2 s per profile; flutter_webrtc in the rooms protocol; ICE as `{candidate:{candidate,sdpMid,sdpMLineIndex}}`
like browsers), `lib/widgets/hub_alerts_layer.dart` in MaterialApp.builder (corner notifications, ringing, call grid; Android
TV: "answer it on your phone…" + Dismiss/Decline). Launcher sets the profile. Android CAMERA permission (camera hardware
optional); iOS/macOS camera + mic descriptions/entitlements. Not compiled here — the user builds.
Tests: tests/test_call_rooms.py (+ test_calls.py for the pair endpoints).

## 34. Mykal's program: athletic return, dog-walk check, meal plan (Dec 15, 2026)
`app/fitness_programs/mykal.json` (built from a script; 3 × 4-week blocks from Wed Dec 16, Mon/Tue/Thu/Sat):
Rhythm (Phase 1, sets [2,3,3,3], baseline tests Sat Dec 19, 1-mile walk test Tue Dec 22) → Engine (Phases 2–3, barbell
lifts, sprints at 80% only after the checkpoint notes, week-8 light week) → Bounce (Phase 5: contrast/jumps/long jump, retest).
Guardrails as Coach Mavae's host rules: PAR-Q all no (old 2005 MCL noted), stop on sharp pain + swap, double progression
(top of range at RPE ≤7), deload, dumbbells capped at his 25–50 lb set, meals never under target, not a doctor/RD.
Trainer-program schema is now richer but optional (Rachel's plan unchanged): per-exercise `sets` (int or by week), `reps`,
`load` (barbell/dumbbell/machine/body/time), `hint/tempo/rest_s/note/cues`, `weeks` filter; day `warmup/cooldown/about/focus`,
`treadmill_by_week` → `day.treadmill` (library id; the card's "Start on the treadmill" opens `/fitness?all=1&treadmill=<id>`,
and `FitnessTreadmill.open(id)` runs it over iFit BLE — speed/incline only, never starts the belt); block `phase`,
`light_weeks`; program `daily` checks (`POST /api/fitness/program/check`, today back 14 days), `equipment`, `start_weights`,
`lower_families`, `health`, `meals` (`GET /api/fitness/program/meals`, MEALS tab), and `version` — a higher bundled version
replaces the stored program keeping checks, swaps, day swaps and avoids. Meal plan avoids his listed allergies (tree nuts,
broccoli); 2,555–2,690 kcal, 162–180 g protein a day vs the app's 2,147 / 127 (profile still says sedentary, 3 days).
Coach Mavae's facts include the program's health note, today's per-move sets × reps and the treadmill session.
Tests: tests/test_fitness_program.py (Mykal tests at the end).

## 35. Memos drop off the board on their own (Dec 17, 2026)
`home_screen.memo_is_finished`: a memo leaves the Home screen and Mavae memo boards (both read `_visible_memos`, as do
Coach Mavae's facts) 24 hours after posting (`MEMO_LIFETIME`), or as soon as every grown-up in the household other than
its writer has tapped "Got it" (same people as `ackers`; kids and extended family aren't asked). The row isn't deleted or
archived, just filtered, so history stays. Tablet inbox copies (`MavaeMessage kind=memo`) are separate and unchanged.
Test: `test_memos_leave_the_board_once_everyone_saw_them_or_after_a_day` in tests/test_gold_stars_v1.py.
