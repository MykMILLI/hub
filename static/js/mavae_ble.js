/* Web Bluetooth inside the Mavae Android app.
   Android's WebView has no navigator.bluetooth, so this gives the page one that the app carries out with the
   phone's own Bluetooth (MavaeAndroid channel -> BleBridge.kt). It covers what static/js/ifit_ble.js (the
   treadmill) and heart-rate straps use: requestDevice (the app shows a picker), gatt.connect/disconnect,
   getPrimaryService, getCharacteristic, start/stopNotifications + 'characteristicvaluechanged',
   writeValue / WithResponse / WithoutResponse, readValue, and 'gattserverdisconnected'.
   In Chrome (or anywhere without the app) it does nothing. */
(() => {
  if (navigator.bluetooth || !window.MavaeAndroid) return;
  const BASE = '-0000-1000-8000-00805f9b34fb';
  const ALIAS = { heart_rate: '180d', heart_rate_measurement: '2a37', body_sensor_location: '2a38', battery_service: '180f', battery_level: '2a19',
    fitness_machine: '1826', treadmill_data: '2acd', device_information: '180a' };
  const full = (u) => {
    if (typeof u === 'number') u = u.toString(16);
    u = String(u || '').toLowerCase();
    if (ALIAS[u]) u = ALIAS[u];
    if (/^[0-9a-f]{4}$/.test(u)) return `0000${u}${BASE}`;
    if (/^[0-9a-f]{8}$/.test(u)) return `${u}${BASE}`;
    return u;
  };
  let seq = 0;
  const waits = {};
  const devices = {};
  const call = (action, args) => new Promise((ok, no) => {
    const id = `ble${++seq}`;
    waits[id] = { ok, no };
    try { window.MavaeAndroid.postMessage(JSON.stringify(Object.assign({ id, action }, args || {}))); }
    catch (err) { delete waits[id]; no(err); }
  });
  const b64 = (data) => {
    const u = data instanceof ArrayBuffer ? new Uint8Array(data) : new Uint8Array(data.buffer, data.byteOffset || 0, data.byteLength);
    let s = '';
    for (let i = 0; i < u.length; i++) s += String.fromCharCode(u[i]);
    return btoa(s);
  };
  const view = (text) => {
    const s = atob(text || '');
    const u = new Uint8Array(s.length);
    for (let i = 0; i < s.length; i++) u[i] = s.charCodeAt(i);
    return new DataView(u.buffer);
  };

  window.__mavaeBle = {
    reply(id, r) {
      const w = waits[id]; if (!w) return;
      delete waits[id];
      if (r && r.ok) { w.ok(r); return; }
      const err = new Error((r && r.message) || 'Bluetooth didn’t work.');
      err.name = (r && r.error) || 'NetworkError';
      w.no(err);
    },
    event(ev) {
      const d = devices[ev && ev.id]; if (!d) return;
      if (ev.type === 'disconnected') {
        d.gatt.connected = false;
        d.dispatchEvent(new Event('gattserverdisconnected'));
      } else if (ev.type === 'value') {
        const c = d._chars[`${ev.service}|${ev.char}`]; if (!c) return;
        c.value = view(ev.data);
        c.dispatchEvent(new Event('characteristicvaluechanged'));
      }
    },
  };

  class Characteristic extends EventTarget {
    constructor(service, uuid, properties) {
      super();
      this.service = service; this.uuid = uuid; this.properties = properties || {}; this.value = null;
      service.device._chars[`${service.uuid}|${uuid}`] = this;
    }
    _args(extra) { return Object.assign({ device: this.service.device.id, service: this.service.uuid, char: this.uuid }, extra); }
    startNotifications() { return call('ble_notify', this._args({ on: true })).then(() => this); }
    stopNotifications() { return call('ble_notify', this._args({ on: false })).then(() => this); }
    _write(data, response) { return call('ble_write', this._args({ data: b64(data), response })).then(() => undefined); }
    writeValue(data) { return this._write(data, true); }
    writeValueWithResponse(data) { return this._write(data, true); }
    writeValueWithoutResponse(data) { return this._write(data, false); }
    readValue() { return call('ble_read', this._args()).then((r) => { this.value = view(r.data); return this.value; }); }
  }
  class Service {
    constructor(device, uuid) { this.device = device; this.uuid = uuid; this.isPrimary = true; }
    getCharacteristic(u) {
      const uuid = full(u);
      return call('ble_char', { device: this.device.id, service: this.uuid, char: uuid })
        .then((r) => this.device._chars[`${this.uuid}|${uuid}`] || new Characteristic(this, uuid, r.properties));
    }
  }
  class Server {
    constructor(device) { this.device = device; this.connected = false; }
    connect() { return call('ble_connect', { device: this.device.id }).then(() => { this.connected = true; return this; }); }
    disconnect() { this.connected = false; call('ble_disconnect', { device: this.device.id }).catch(() => {}); }
    getPrimaryService(u) { const uuid = full(u); return call('ble_service', { device: this.device.id, service: uuid }).then(() => new Service(this.device, uuid)); }
  }
  class Device extends EventTarget {
    constructor(id, name) { super(); this.id = id; this.name = name || ''; this.gatt = new Server(this); this._chars = {}; devices[id] = this; }
  }

  const bluetooth = {
    getAvailability: () => Promise.resolve(true),
    requestDevice(options = {}) {
      const filters = (options.filters || []).map((f) => ({ services: (f.services || []).map(full), namePrefix: f.namePrefix || '', name: f.name || '' }));
      return call('ble_request', { filters, acceptAll: !!options.acceptAllDevices })
        .then((r) => devices[r.device] || new Device(r.device, r.name));
    },
  };
  try { Object.defineProperty(navigator, 'bluetooth', { value: bluetooth, configurable: true }); }
  catch (_) { window.navigator.bluetooth = bluetooth; }
})();
