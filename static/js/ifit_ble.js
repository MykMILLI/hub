/* iFit treadmill over Web Bluetooth (Chrome on Android, Windows, macOS, ChromeOS, Linux).
   A JavaScript port of the iFit BLE protocol from ianchi/ifit (MIT License, Copyright (c) the
   ianchi/ifit authors; protocol reverse-engineered by zwifit, activation codes from qdomyos-zwift).

   Safety: this never starts the belt. You start it on the console (with the safety key on);
   the app then sets speed and incline, and "Stop" asks the treadmill to pause. The safety key
   always works.

   window.IFitTreadmill: connect() -> { name, units, maxSpeed, maxIncline }, setSpeed(mph),
   setIncline(%), pause(), onData(fn({mph, incline, pulse, mode})), disconnect().
   window.HeartRateStrap: connect(), onBpm(fn(bpm)), disconnect(). */
(() => {
  const SERVICE = '00001533-1412-efde-1523-785feabcd123';
  const RX = '00001535-1412-efde-1523-785feabcd123';      // notifications from the treadmill
  const TX = '00001534-1412-efde-1523-785feabcd123';      // writes to the treadmill
  const CMD = { WRITE_AND_READ: 0x02, SUPPORTED_CAPABILITIES: 0x80, EQUIPMENT_INFORMATION: 0x81, SUPPORTED_COMMANDS: 0x88, ENABLE: 0x90 };
  const GENERAL = 2;
  const MODE = { 0: 'unknown', 1: 'idle', 2: 'running', 3: 'paused', 4: 'summary', 7: 'settings', 8: 'no safety key', 10: 'warm-up' };

  // name: [id, size, kind]  (kind: d = /100, b = bool, i = int, p = pulse)
  const CH = {
    Kph: [0, 2, 'd'], Incline: [1, 2, 'd'], Distance: [6, 4, 'i'], Pulse: [10, 4, 'p'], Mode: [12, 1, 'i'],
    CurrentKph: [16, 2, 'd'], CurrentIncline: [17, 2, 'd'], CurrentTime: [20, 4, 'i'],
    MaxIncline: [27, 2, 'd'], MinIncline: [28, 2, 'd'], MaxKph: [30, 2, 'd'], MinKph: [31, 2, 'd'], Metric: [36, 1, 'b'], MaxPulse: [49, 1, 'i'],
  };
  // Activation codes (from ianchi/ifit codes.csv): the 705 CST's two first, then close relatives.
  const CODES = [
    ['04009624a83aca68fc862ecc50f29250f49e26f4982afab84c16de9c20e2a2a080020000', 'ProForm 705 CST'],
    ['040041587d90b1d0f5284178adc0f1207588c1185d90d1105588c1386da0114080020000', 'ProForm 705 CST (V80.44)'],
    ['040036a4087aea68dc46ce4cb032b250d45ec674f86a1ab82cd67e1c8022c2a080020000', 'ProForm 505 CST / ProShox 2'],
    ['04001978e540a9108df869d845b039a03db839b825a029d04df869188530d94080020000', 'ProForm C700'],
    ['0400ee4490ea42a8f456b62c88e25ad03c8e1e94e07af278c446c67cf872eaa080020000', 'ProForm L6'],
  ];
  const hex = (h) => Uint8Array.from(h.match(/../g).map((x) => parseInt(x, 16)));
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));

  // ---------------------------------------------------------------- framing (protocol.py)
  function buildRequest(equipment, command, payload = []) {
    const length = payload.length + 4;
    const buf = new Uint8Array(length + 4);
    let sum = equipment + length + command;
    buf.set([2, 4, 2, length, equipment, length, command], 0);
    payload.forEach((b, i) => { buf[7 + i] = b; sum += b; });
    buf[7 + payload.length] = sum & 0xff;
    return buf;
  }
  function chunks(request) {
    const n = Math.ceil(request.length / 18);
    const out = [Uint8Array.from([0xfe, 2, request.length, n + 1])];
    for (let i = 0, off = 0; off < request.length; i++) {
      const len = i < n - 1 ? 18 : ((request.length - 1) % 18) + 1;
      const m = new Uint8Array(20);
      m[0] = off + len >= request.length ? 0xff : i; m[1] = len;
      m.set(request.subarray(off, off + len), 2);
      out.push(m); off += len;
    }
    return out;
  }
  function bitmap(supported, names) {
    const buf = [0];
    for (const name of names) {
      const id = CH[name][0];
      if (!supported.has(id)) continue;
      const pos = Math.floor(id / 8) + 1;
      while (buf.length <= pos) buf.push(0);
      if (pos > buf[0]) buf[0] = pos;
      buf[pos] |= 1 << (id - (pos - 1) * 8);
    }
    return buf;
  }
  function encode(name, value) {
    const [, size, kind] = CH[name];
    const v = kind === 'd' ? Math.round(value * 100) : kind === 'b' ? (value ? 1 : 0) : Math.round(value);
    return Array.from({ length: size }, (_, i) => (v >> (8 * i)) & 0xff);
  }
  function decode(kind, size, buf, pos) {
    let v = 0; for (let i = size - 1; i >= 0; i--) v = v * 256 + buf[pos + i];
    if (kind === 'd') return v / 100;
    if (kind === 'b') return buf[pos] === 1;
    if (kind === 'p') return buf[pos];
    return v;
  }
  function parseHeader(res, command) {
    if (res.length < 4 || res.length !== res[3] + 4) throw new Error('bad response length');
    if (res[6] !== command) throw new Error(`expected command ${command}, got ${res[6]}`);
    if (res[7] !== 2) throw new Error(`treadmill said no (code ${res[7]})`);
    return { equipment: res[4] };
  }
  function supportedFrom(res) {
    const ids = new Set(); const len = res[16];
    for (let o = 0; o < len; o++) for (let bit = 0; bit < 8; bit++) if (res[17 + o] & (1 << bit)) ids.add(o * 8 + bit);
    return ids;
  }

  // ---------------------------------------------------------------- the treadmill
  class Treadmill {
    constructor() { this.dev = null; this.tx = null; this.queue = Promise.resolve(); this.listeners = []; this.poll = null; this.info = null; this.equipment = GENERAL; }
    static get supported() { return !!navigator.bluetooth; }
    onData(fn) { this.listeners.push(fn); }

    async connect(log = () => {}) {
      if (!navigator.bluetooth) throw new Error('This browser has no Bluetooth. Use Chrome on an Android tablet or a laptop next to the treadmill.');
      this.dev = await navigator.bluetooth.requestDevice({ filters: [{ services: [SERVICE] }, { namePrefix: 'I_TL' }, { namePrefix: 'I_' }], optionalServices: [SERVICE] });
      this.dev.addEventListener('gattserverdisconnected', () => this._lost());
      log('Connecting…');
      const server = await this.dev.gatt.connect();
      const svc = await server.getPrimaryService(SERVICE);
      this.tx = await svc.getCharacteristic(TX);
      const rx = await svc.getCharacteristic(RX);
      rx.addEventListener('characteristicvaluechanged', (e) => this._notify(new Uint8Array(e.target.value.buffer)));
      await rx.startNotifications();
      await sleep(600);
      log('Reading the treadmill…');
      const [head, res] = await this._send(CMD.EQUIPMENT_INFORMATION);
      this.equipment = head.equipment; this.supported = supportedFrom(res);
      const lim = await this.read(['MaxIncline', 'MinIncline', 'MaxKph', 'MinKph', 'Metric']);
      // A US console usually speaks mph even though the value is called "Kph" (max 12 = mph).
      const mphUnits = lim.Metric === false && lim.MaxKph > 0 && lim.MaxKph <= 12.5;
      this.units = mphUnits ? 'mph' : 'kph';
      log('Unlocking speed and incline control…');
      const saved = localStorage.getItem('ifit-code');
      const tries = saved ? [[saved, 'saved']].concat(CODES.filter(([c]) => c !== saved)) : CODES;
      for (const [code, model] of tries) {
        try {
          await this._send(CMD.ENABLE, Array.from(hex(code)));
          await this.read(['MaxIncline']);
          localStorage.setItem('ifit-code', code); this.model = model; break;
        } catch (_) { this.model = null; }
      }
      if (!this.model) throw new Error("Connected, but the treadmill didn't accept any activation code, so the app can only read it. Speed and incline stay manual.");
      const toMph = (v) => (this.units === 'mph' ? v : v / 1.609344);
      this.info = { name: this.dev.name || 'Treadmill', model: this.model, units: this.units,
        maxSpeed: Math.round(toMph(lim.MaxKph || 19.3) * 10) / 10, minSpeed: Math.round(toMph(lim.MinKph || 0.8) * 10) / 10,
        maxIncline: lim.MaxIncline || 12, minIncline: lim.MinIncline || 0 };
      this.poll = setInterval(() => this._tick(), 2000);
      return this.info;
    }
    disconnect() { clearInterval(this.poll); this.poll = null; try { this.dev?.gatt?.disconnect(); } catch (_) {} }
    _lost() { clearInterval(this.poll); this.poll = null; this.listeners.forEach((fn) => fn({ disconnected: true })); }

    async _tick() {
      if (this.busy) return;
      this.busy = true;
      try {
        const v = await this.read(['Kph', 'CurrentKph', 'CurrentIncline', 'Pulse', 'Mode']);
        const mph = this.units === 'mph' ? v.CurrentKph : v.CurrentKph / 1.609344;
        const data = { mph: Math.round((mph || 0) * 10) / 10, incline: v.CurrentIncline || 0, pulse: v.Pulse || 0, mode: MODE[v.Mode] || 'unknown', running: v.Mode === 2 };
        this.last = data; this.listeners.forEach((fn) => fn(data));
      } catch (_) { /* a missed poll is fine */ }
      this.busy = false;
    }
    async setSpeed(mph) {
      const lim = this.info;
      mph = Math.max(lim.minSpeed, Math.min(lim.maxSpeed, mph));
      return this.write({ Kph: this.units === 'mph' ? mph : mph * 1.609344 });
    }
    async setIncline(pct) { return this.write({ Incline: Math.max(this.info.minIncline, Math.min(this.info.maxIncline, pct)) }); }
    async pause() { return this.write({ Mode: 3 }); }

    async read(names) { return this.writeAndRead({}, names); }
    async write(values) { return this.writeAndRead(values, []); }
    async writeAndRead(values, reads) {
      const names = Object.keys(values).filter((n) => CH[n] && this.supported?.has(CH[n][0])).sort((a, b) => CH[a][0] - CH[b][0]);
      const readable = reads.filter((n) => CH[n] && this.supported?.has(CH[n][0])).sort((a, b) => CH[a][0] - CH[b][0]);
      const payload = [...bitmap(this.supported, names), ...names.flatMap((n) => encode(n, values[n])), ...bitmap(this.supported, readable)];
      const [, res] = await this._send(CMD.WRITE_AND_READ, payload);
      const out = {}; let pos = 8;
      for (const n of readable) { const [, size, kind] = CH[n]; out[n] = decode(kind, size, res, pos); pos += size; }
      return out;
    }
    _send(command, payload = []) {
      // One request at a time; each answer arrives over several notifications.
      const job = this.queue.then(async () => {
        const req = buildRequest(this.equipment, command, payload);
        const answer = new Promise((ok, no) => { this.pending = { ok, no, buf: null, count: 0 }; setTimeout(() => no(new Error('the treadmill did not answer')), 10000); });
        for (const m of chunks(req)) { await this.tx.writeValueWithoutResponse(m); await sleep(200); }   // the library's pacing
        const res = await answer;
        return [parseHeader(res, command), res];
      });
      this.queue = job.catch(() => {});
      return job;
    }
    _notify(m) {
      const p = this.pending; if (!p) return;
      try {
        if (m[0] === 0xfe) { p.buf = new Uint8Array(m[2]); p.count = m[3] - 1; return; }
        if (!p.buf) throw new Error('no header');
        const pos = (m[0] === 0xff ? p.count - 1 : m[0]) * 18;
        p.buf.set(m.subarray(2, 2 + m[1]), pos);
        if (m[0] === 0xff) {
          const sum = p.buf.slice(4, -1).reduce((a, b) => a + b, 0) & 0xff;
          if (p.buf.length > 5 && sum !== p.buf[p.buf.length - 1]) throw new Error('checksum');
          this.pending = null; p.ok(p.buf);
        }
      } catch (err) { this.pending = null; p.no(err); }
    }
  }

  // ---------------------------------------------------------------- any Bluetooth heart-rate strap / watch broadcast
  class Strap {
    constructor() { this.dev = null; this.fns = []; }
    onBpm(fn) { this.fns.push(fn); }
    async connect() {
      if (!navigator.bluetooth) throw new Error('This browser has no Bluetooth.');
      this.dev = await navigator.bluetooth.requestDevice({ filters: [{ services: ['heart_rate'] }] });
      const ch = await (await (await this.dev.gatt.connect()).getPrimaryService('heart_rate')).getCharacteristic('heart_rate_measurement');
      ch.addEventListener('characteristicvaluechanged', (e) => {
        const v = e.target.value; const bpm = v.getUint8(0) & 1 ? v.getUint16(1, true) : v.getUint8(1);
        this.fns.forEach((fn) => fn(bpm));
      });
      await ch.startNotifications();
      return this.dev.name || 'Heart-rate monitor';
    }
    disconnect() { try { this.dev?.gatt?.disconnect(); } catch (_) {} }
  }

  window.IFitTreadmill = Treadmill;
  window.HeartRateStrap = Strap;
  window.IFitProtocol = { buildRequest, chunks, bitmap, encode, decode, supportedFrom };   // for tests
})();
