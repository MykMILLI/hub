// Microphone helper for Mavae (voice profiles and "Hey Mavae").
// Captures the mic and hands out 16 kHz, 16-bit mono PCM in small chunks.
(function () {
  function downsampler(fromRate) {
    var ratio = fromRate / 16000;
    var carry = new Float32Array(0);
    return function (input) {
      var data = new Float32Array(carry.length + input.length);
      data.set(carry, 0);
      data.set(input, carry.length);
      var outLength = Math.floor(data.length / ratio);
      var out = new Int16Array(outLength);
      for (var i = 0; i < outLength; i++) {
        // Average the samples that fall into this output sample (simple low-pass).
        var start = Math.floor(i * ratio);
        var end = Math.min(data.length, Math.floor((i + 1) * ratio));
        var sum = 0;
        for (var j = start; j < end; j++) sum += data[j];
        var v = sum / Math.max(1, end - start);
        v = Math.max(-1, Math.min(1, v));
        out[i] = v < 0 ? v * 0x8000 : v * 0x7fff;
      }
      carry = data.slice(Math.floor(outLength * ratio));
      return out;
    };
  }

  // start(onChunk) -> Promise<stop()>. onChunk gets an Int16Array (~100 ms).
  function start(onChunk) {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      return Promise.reject(new Error('This browser can’t use the microphone here.'));
    }
    return navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true }
    }).then(function (stream) {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      var ctx = new Ctx();
      var source = ctx.createMediaStreamSource(stream);
      var node = ctx.createScriptProcessor(4096, 1, 1);
      var down = downsampler(ctx.sampleRate);
      var pending = [];
      var pendingLength = 0;
      node.onaudioprocess = function (e) {
        var pcm = down(e.inputBuffer.getChannelData(0));
        pending.push(pcm);
        pendingLength += pcm.length;
        if (pendingLength >= 1600) {
          var chunk = new Int16Array(pendingLength);
          var at = 0;
          pending.forEach(function (p) { chunk.set(p, at); at += p.length; });
          pending = [];
          pendingLength = 0;
          onChunk(chunk);
        }
      };
      source.connect(node);
      node.connect(ctx.destination);
      if (ctx.state === 'suspended') ctx.resume().catch(function () {});
      return function stop() {
        try { node.disconnect(); source.disconnect(); } catch (_) {}
        stream.getTracks().forEach(function (t) { t.stop(); });
        ctx.close().catch(function () {});
      };
    });
  }

  function toBase64(int16) {
    var bytes = new Uint8Array(int16.buffer, int16.byteOffset, int16.byteLength);
    var binary = '';
    for (var i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return btoa(binary);
  }

  function level(int16) {
    var sum = 0;
    for (var i = 0; i < int16.length; i++) sum += int16[i] * int16[i];
    return Math.sqrt(sum / Math.max(1, int16.length)) / 32768;
  }

  window.MavaeMic = { start: start, toBase64: toBase64, level: level };
})();
