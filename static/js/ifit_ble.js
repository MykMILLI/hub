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
  const CMD = { WRITE_AND_READ: 0x02, SUPPORTED_CAPABILITIES: 0x80, EQUIPMENT_INFORMATION: 0x81, EQUIPMENT_REFERENCE: 0x82, EQUIPMENT_FIRMWARE: 0x84, SUPPORTED_COMMANDS: 0x88, ENABLE: 0x90, EQUIPMENT_SERIAL: 0x95 };
  const GENERAL = 2;
  const MODE = { 0: 'unknown', 1: 'idle', 2: 'running', 3: 'paused', 4: 'summary', 7: 'settings', 8: 'no safety key', 10: 'warm-up' };

  // name: [id, size, kind]  (kind: d = /100, b = bool, i = int, p = pulse)
  const CH = {
    Kph: [0, 2, 'd'], Incline: [1, 2, 'd'], Distance: [6, 4, 'i'], Pulse: [10, 4, 'p'], Mode: [12, 1, 'i'],
    CurrentKph: [16, 2, 'd'], CurrentIncline: [17, 2, 'd'], CurrentTime: [20, 4, 'i'],
    MaxIncline: [27, 2, 'd'], MinIncline: [28, 2, 'd'], MaxKph: [30, 2, 'd'], MinKph: [31, 2, 'd'], Metric: [36, 1, 'b'], MaxPulse: [49, 1, 'i'],
  };
  // Activation codes: all of ianchi/ifit's codes.csv, the 705 CST's first, then other ProForm consoles.
  const CODES = [
    ["0400582cf2ce9c784e2af0d4ba9674705622081ce2feccc8dedaa0a4aaa6a4e060020000", "proform_treadmill_705_cst (2015 console, firmware 0.1.12132015)"],   // captured from the iFit app, Dec 6 2026
    ["04009624a83aca68fc862ecc50f29250f49e26f4982afab84c16de9c20e2a2a080020000", "proform_treadmill_705_cst"],
    ["040041587d90b1d0f5284178adc0f1207588c1185d90d1105588c1386da0114080020000", "proform_treadmill_705_cst_V80_44"],
    ["040036a4087aea68dc46ce4cb032b250d45ec674f86a1ab82cd67e1c8022c2a080020000", "proform_505_cst_80_44;proform_595i_proshox2;proform_proshox2"],
    ["0400e1d8ddd0d1d0d5e8e1f80d00112055486198bdd0f110354861b8cde0314080020000", "proform_treadmill_505_cst"],
    ["0400ee4490ea42a8f456b62c88e25ad03c8e1e94e07af278c446c67cf872eaa080020000", "proform_treadmill_l6_0s"],
    ["0701c86c02ae4cf89e4ae0944af6a47006c2985c12de9c480efab0645a06f4e098020000", "proform_treadmill_995i"],
    ["0798e93895e03990fd58b91875d049a00d98e978f540d950dd58d958d550c940a0020000", "proform_carbon_tl"],
    ["0701577093bce7003b5487b0e32c5780db145790d31c4780fb3467d0036cd70090020000", "proform_treadmill_1500_pro"],
    ["070193c0ff346ba0ef2c63a0ff348bc00f7cd3007fd40b60cf2c83e07fd42b8090020000", "proform_treadmill_c960i"],
    ["0400fda85908c57039e0ad6829e8a5602910dd88792805f0d9806d482908e5c080020000", "proform_performance_300i"],
    ["04005d28f9c8a57059200de8c9a8856049503d0819e8e5f0f9c0cdc8c9c8c5c080020000", "proform_performance_400i"],
    ["04001978e540a9108df869d845b039a03db839b825a029d04df869188530d94080020000", "proform_treadmill_c700"],
    ["0701dd2879c82570d9208de849a80560c950bd0899e865f079c04dc849c845c098020000", "proform_carbon_tl_PFTL59720"],
    ["040031980d70e150c548b138bd20a120a528d158cd70e19005a851f89d00a14080020000", "proform_treadmill_sport_70"],
    ["070183008f149b20bf4cd3600f943bc07f1ca340efb45be0bf4c13a06f34fb8088020000", "proform_treadmill_575i"],
    ["071aa43cce66f09822c26c04a65ef8b05aeab44c1ed66028f2b27c34f6ae6860a0020000", "proform_treadmill_8_7"],
    ["070172f474f27e08801eaa3ccc5ae69008a642e48422ce9830ce9a2cfc8a562098020000", "proform_8_5_treadmill"],
    ["0400d97825c06910cd7829d88530f9a07d38f9b86520e9d08d782918c5b0994080020000", "proform_treadmill_sport_8_5"],
    ["0400b9f84580c9106db80958a5f059a01d78d93885e049d02db80998e570f94080020000", "proform_treadmill_sport_8_5_2"],
    ["070113c07f34eba06f2ce3a07f340bc08f7c5300ffd48b604f2c03e0ffd4ab8090020000", "proform_pro_1000_treadmill"],
    ["0400b04cda7e14b846fa9834d2863cf09e52e0bc4a0ec488560ac8844236ece080020000", "proform_treadmill_z1300i"],
    ["040028eca26e2cf8be8a4014eab684702602f8dcb29e7c482e3a10e4fac6d4e080020000", "proform_trainer_8_0"],
    ["0701e23484d22e88d03e9afc5cba1690f846d224b4029e1860ee6aec6cea662098020000", "proform_cadence_lt;proform_treadmill_8_0"],
    ["04009118ad30c150e58811b85de08120c56831d86d30c19025e8b1783dc0814080020000", "proform_treadmill_9_0"],
    ["0701927454321e08e0decabcac9a86906866626464626e98908ebaacdccaf62080020000", "proform_treadmill_1800i"],
    ["070153c03fb42ba02fac23a03fb44bc04ffc9300bf54cb600fac43e0bf54eb8088020000", "proform_treadmill_se"],
    ["0701e1d8ddd0d1d0d5e8e1f80d00112055486198bdd0f110354861b8cde0314098020000", "proform_carbon_tl_PFTL59722c"],
    ["076ea6e4185a9ae82c66be0c4092e25084fe56b4e84aaa389cf64edc308212a0a0020000", "proform_treadmill_carbon_tls"],
    ["07015624e8ba8a683c06eecc90725250341ee6f4d8aabab88c969e9c606262a098020000", "proform_treadmill_sport_3_0"],
    ["07e6dad4ccc2c6c8c8cec2dcd4eafe1000362a447c92b6d8f81e324c64bace20a0020000", "nordictrack_series_7"],
    ["040061d85dd051d055e861f88d009120d548e1983dd07110b548e1b84de0b14080020000", "nordictrack10"],
    ["07018d68492815f0e9c0bda89988756079704d484948757069609d88b9a8d5c0a0020000", "nordictrack_tseries5_treadmill"],
    ["07e0d5c8c1b8bdb0b1b0b5c8c1d8ede01100352841789db0d1f015284198adc0a0020000", "nordictrack_treadmill_exp_5i"],
    ["04005978a5c0e9104d78a9d8053079a0fd3879b8e52069d00d78a91845b0194080020000", "nordictrack_incline_trainer_x7i"],
    ["070138ac128efc78ee6ad054da56d470f662e89c02be2cc87e1a8024ca6604e098020000", "nordictrack_s25_treadmill"],
    ["0701e58831d88d30e1904508b1783de0a16025e8d1984d30e1d0856851381dc098020000", "nordictrack_s25i_treadmill"],
    ["0400c5085198ed3081d02588d1389de041a00568f158ad30811065e871f87dc080020000", "nordictrack_t70"],
    ["0701ff50ab0c6fc02384ff50cb3caf0093e47ff04bcc4fc043c47ff06b1c8f00a0020000", "nordictrack_elite_800"],
    ["0701cec4b0aaa2a8949696aca8a2bad0dccefe14003a52786486a6fc18324aa088020000", "nordictrack_t65s_treadmill_81_miles;nordictrack_t65s_treadmill"],
    ["0701f4fcfe06001812223c44567e88b0aacae40c2e7690a8c2122c7486ce186098020000", "nordictrack_t65s_83_treadmill"],
    ["07013ba01784f360d75cdb40c744c340c74cfb60178433a057fc9b00a744e38088020000", "nordictrack_s20_treadmill"],
    ["070185089118ad30c150e58811b85de08120c56831d86d30c19025e8b1783dc098020000", "nordictrack_s20i_treadmill"],
    ["078ed62468ba0a68bc066ecc1072d250b41e66f458aa3ab80c961e9ce062e2a0a0020000", "nordictrack_treadmill_ultra_le"],
    ["0701643c0ee6b09862422c04e6deb8b09a6a744c5e56202832323c34362e286098020000", "nordictrack_s30_treadmill"],
    ["070110cc7a3ef4b8663af8b472461cf0be92403ceacea488764a2804e2f6cce098020000", "generic"],
  ];
  const hex = (h) => Uint8Array.from(h.match(/../g).map((x) => parseInt(x, 16)));
  const sleep = (ms) => new Promise((ok) => setTimeout(ok, ms));
  const toHex = (b) => Array.from(b || [], (x) => x.toString(16).padStart(2, '0')).join('');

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

    async connect(log = () => {}, { codes: own = [] } = {}) {
      if (!navigator.bluetooth) throw new Error('This browser has no Bluetooth. Use Chrome on an Android tablet or a laptop next to the treadmill.');
      const diag = this.diag = [];
      const note = (line) => { diag.push(line); };
      this.dev = await navigator.bluetooth.requestDevice({ filters: [{ services: [SERVICE] }, { namePrefix: 'I_TL' }, { namePrefix: 'I_' }], optionalServices: [SERVICE] });
      this.dev.addEventListener('gattserverdisconnected', () => this._lost());
      note(`device: ${this.dev.name || '(no name)'}`);
      log('Connecting…');
      const server = await this.dev.gatt.connect();
      const svc = await server.getPrimaryService(SERVICE);
      this.tx = await svc.getCharacteristic(TX);
      const rx = await svc.getCharacteristic(RX);
      rx.addEventListener('characteristicvaluechanged', (e) => this._notify(new Uint8Array(e.target.value.buffer)));
      await rx.startNotifications();
      await sleep(600);
      log('Reading the treadmill…');
      // The same start-up conversation as ianchi/ifit: who are you, what can you do, model/firmware/serial.
      const [head, res] = await this._send(CMD.EQUIPMENT_INFORMATION);
      this.equipment = head.equipment; this.supported = supportedFrom(res);
      note(`equipment type ${head.equipment}; characteristics ${[...this.supported].sort((a, b) => a - b).join(',')}`);
      const ask = async (cmd, name, payload = []) => {
        try { const [, r] = await this._send(cmd, payload, 4000); note(`${name}: ${toHex(r)}`); return r; }
        catch (err) { note(`${name}: ${err.message}`); return null; }
      };
      await ask(CMD.SUPPORTED_CAPABILITIES, 'capabilities');
      const cmds = await ask(CMD.SUPPORTED_COMMANDS, 'commands');
      const supportedCmds = cmds && cmds.length > 9 ? Array.from(cmds.slice(9, 9 + cmds[8])) : null;
      for (const [cmd, name] of [[CMD.EQUIPMENT_REFERENCE, 'reference'], [CMD.EQUIPMENT_FIRMWARE, 'firmware'], [CMD.EQUIPMENT_SERIAL, 'serial']]) {
        if (!supportedCmds || supportedCmds.includes(cmd)) await ask(cmd, name, [0, 0]);
      }
      const lim = await this.read(['MaxIncline', 'MinIncline', 'MaxKph', 'MinKph', 'Metric']);
      note(`limits ${JSON.stringify(lim)}`);
      // A US console usually speaks mph even though the value is called "Kph" (max 12 = mph).
      const mphUnits = lim.Metric === false && lim.MaxKph > 0 && lim.MaxKph <= 12.5;
      this.units = mphUnits ? 'mph' : 'kph';
      const toMph = (v) => (this.units === 'mph' ? v : v / 1.609344);
      this.info = { name: this.dev.name || 'Treadmill', model: null, units: this.units, controllable: false,
        maxSpeed: Math.round(toMph(lim.MaxKph || 19.3) * 10) / 10, minSpeed: Math.round(toMph(lim.MinKph || 0.8) * 10) / 10,
        maxIncline: lim.MaxIncline || 12, minIncline: lim.MinIncline || 0 };

      // This treadmill's own code (captured from the iFit app) first, then the last one that worked, then the list.
      const saved = localStorage.getItem('ifit-code');
      const mine = own.filter((c) => /^[0-9a-f]{72}$/i.test(c || '')).map((c) => [c.toLowerCase(), 'your code']);
      if (saved && !mine.some(([c]) => c === saved)) mine.push([saved, 'saved code']);
      const tries = mine.concat(CODES.filter(([c]) => !mine.some(([m]) => m === c)));
      for (let i = 0; i < tries.length; i++) {
        const [code, model] = tries[i];
        log(`Unlocking speed and incline (${i + 1}/${tries.length})…`);
        try {
          await this._send(CMD.ENABLE, Array.from(hex(code)), 4000);
          await this.read(['MaxIncline', 'MinIncline']);
          localStorage.setItem('ifit-code', code); this.info.model = /^(saved|your) code$/.test(model) ? 'your treadmill' : model.replace(/^proform_treadmill_/, 'ProForm ').replace(/_/g, ' ').replace(/\bcst\b/i, 'CST');
          this.info.controllable = true; note(`unlocked with ${model}`); break;
        } catch (err) {
          note(`${model}: ${err.message}`);
          if (/did not answer/.test(err.message)) await this._settle();       // a late answer must not spoil the next try
        }
      }
      if (!this.info.controllable) {
        // Some older consoles take commands without any unlock: try a harmless one (incline target = where it is now).
        try {
          const now = await this.read(['Incline']);
          await this.write({ Incline: now.Incline ?? this.info.minIncline });
          this.info.controllable = true; this.info.model = 'your treadmill (no code needed)'; note('writes accepted without an activation code');
        } catch (err) { note(`write without a code: ${err.message}`); }
      }
      if (!this.info.controllable) note('no activation code accepted: read-only');
      this.poll = setInterval(() => this._tick(), 2000);
      return this.info;
    }
    diagnostics() { return (this.diag || []).join('\n'); }
    async _settle() { this.pending = null; await sleep(1500); this.pending = null; }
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
    _canDrive() { if (!this.info?.controllable) throw new Error('The treadmill is connected read-only (it did not accept an activation code).'); }
    async setSpeed(mph) {
      this._canDrive();
      const lim = this.info;
      mph = Math.max(lim.minSpeed, Math.min(lim.maxSpeed, mph));
      return this.write({ Kph: this.units === 'mph' ? mph : mph * 1.609344 });
    }
    async setIncline(pct) { this._canDrive(); return this.write({ Incline: Math.max(this.info.minIncline, Math.min(this.info.maxIncline, pct)) }); }
    async pause() { this._canDrive(); return this.write({ Mode: 3 }); }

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
    _send(command, payload = [], timeoutMs = 10000) {
      // One request at a time; each answer arrives over several notifications.
      const job = this.queue.then(async () => {
        const req = buildRequest(this.equipment, command, payload);
        let p;
        const answer = new Promise((ok, no) => { p = { ok, no, buf: null, count: 0 }; this.pending = p; });
        answer.catch(() => {});
        for (const m of chunks(req)) { await this.tx.writeValueWithoutResponse(m); await sleep(200); }   // the library's pacing
        // The clock starts once the whole request is out.
        const timer = setTimeout(() => { if (this.pending === p) this.pending = null; p.no(new Error('the treadmill did not answer')); }, timeoutMs);
        const res = await answer.finally(() => clearTimeout(timer));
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
