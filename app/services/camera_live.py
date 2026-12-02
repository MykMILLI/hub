"""Live camera video, shared: one camera connection, any number of viewers.

Cameras like the Reolink E1 Pro only accept a few RTSP connections at a time. The
old way opened one ffmpeg (and one camera connection) per tile, per screen, so with
a few Mavae screens and the Cameras page open the camera started refusing and
tiles went black.

Here each (camera, stream) gets ONE ffmpeg that copies the camera's own H.264
video (no re-encoding, so full quality and smooth motion) into fragmented MP4.
Every viewer gets the same fragments; the browser plays them with Media Source
Extensions (static/js/cam_player.js).

- A fragment always starts on a keyframe (frag_keyframe), so a new viewer can
  start with the newest fragment, and a slow viewer can skip fragments safely.
- If the camera stops sending for STALL_SECONDS, ffmpeg is restarted; viewers
  are disconnected and their player reconnects on its own.
- With nobody watching for IDLE_SECONDS, the camera connection is closed.
"""
from __future__ import annotations

import logging
import queue
import struct
import subprocess
import threading
import time

LOGGER = logging.getLogger(__name__)

STALL_SECONDS = 12
IDLE_SECONDS = 20
VIEWER_QUEUE = 40          # fragments a viewer may fall behind before skipping
MAX_BOX = 32 * 1024 * 1024


def ffmpeg_command(rtsp_url: str) -> list[str]:
    return [
        'ffmpeg', '-nostdin', '-loglevel', 'error',
        '-rtsp_transport', 'tcp', '-timeout', '5000000',
        '-i', rtsp_url,
        '-map', '0:v:0', '-map', '0:a:0?',
        '-c:v', 'copy', '-c:a', 'aac', '-b:a', '48k', '-ac', '1',
        '-avoid_negative_ts', 'make_zero',
        '-f', 'mp4', '-movflags', 'frag_keyframe+empty_moov+default_base_moof',
        'pipe:1',
    ]


class Mp4Boxes:
    """Splits a fragmented-MP4 byte stream into the init segment and fragments."""

    def __init__(self):
        self.buf = bytearray()
        self.init = bytearray()
        self.init_done = False
        self.moof = None

    def feed(self, chunk: bytes):
        """Yields ('init', bytes) once, then ('frag', bytes) for each moof+mdat."""
        self.buf += chunk
        while len(self.buf) >= 8:
            size, kind = struct.unpack('>I4s', self.buf[:8])
            header = 8
            if size == 1:
                if len(self.buf) < 16:
                    return
                size = struct.unpack('>Q', self.buf[8:16])[0]
                header = 16
            if size < header or size > MAX_BOX:
                raise ValueError(f'bad MP4 box {kind!r} of {size} bytes')
            if len(self.buf) < size:
                return
            box = bytes(self.buf[:size])
            del self.buf[:size]
            if not self.init_done:
                if kind == b'moof':
                    self.init_done = True
                    yield 'init', bytes(self.init)
                    self.moof = box
                else:
                    self.init += box
                continue
            if kind == b'moof':
                self.moof = box
            elif kind == b'mdat' and self.moof is not None:
                yield 'frag', self.moof + box
                self.moof = None


class Viewer:
    def __init__(self):
        self.q: queue.Queue = queue.Queue(maxsize=VIEWER_QUEUE)
        self.closed = False

    def push(self, item) -> None:
        try:
            self.q.put_nowait(item)
        except queue.Full:
            # Too far behind (slow Wi-Fi): drop what's waiting. Every fragment starts
            # on a keyframe, so the picture just jumps ahead to now.
            try:
                while True:
                    self.q.get_nowait()
            except queue.Empty:
                pass
            if item is None:
                self.q.put_nowait(None)
            # (a fragment pushed after the drain is skipped; the next one plays)

    def end(self) -> None:
        self.closed = True
        try:
            self.q.put_nowait(None)
        except queue.Full:
            self.push(None)


class LiveStream:
    def __init__(self, key: str, rtsp_url: str, popen=subprocess.Popen):
        self.key = key
        self.url = rtsp_url
        self.popen = popen
        self.lock = threading.Lock()
        self.viewers: set[Viewer] = set()
        self.init: bytes | None = None
        self.last_frag: bytes | None = None
        self.proc = None
        self.thread: threading.Thread | None = None
        self.last_data = 0.0
        self.empty_since: float | None = None
        self.failures = 0
        self.error = ''

    # ------------------------------------------------------------ viewers
    def join(self) -> Viewer:
        viewer = Viewer()
        with self.lock:
            self.viewers.add(viewer)
            self.empty_since = None
            if self.init is not None:
                viewer.push(self.init)
                if self.last_frag is not None:
                    viewer.push(self.last_frag)
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, name=f'cam-live-{self.key}', daemon=True)
                self.thread.start()
        return viewer

    def leave(self, viewer: Viewer) -> None:
        with self.lock:
            self.viewers.discard(viewer)
            if not self.viewers:
                self.empty_since = time.monotonic()

    def _broadcast(self, item) -> None:
        with self.lock:
            viewers = list(self.viewers)
        for viewer in viewers:
            viewer.push(item)

    def _end_viewers(self) -> None:
        with self.lock:
            viewers = list(self.viewers)
            self.viewers.clear()
            self.init = None
            self.last_frag = None
            self.empty_since = time.monotonic()
        for viewer in viewers:
            viewer.end()

    def _idle(self) -> bool:
        with self.lock:
            return not self.viewers and self.empty_since is not None and time.monotonic() - self.empty_since > IDLE_SECONDS

    # ------------------------------------------------------------ the camera connection
    def _run(self) -> None:
        while True:
            if self._idle():
                return
            ok = self._one_session()
            self._end_viewers()
            if self._idle():
                return
            self.failures = 0 if ok else min(self.failures + 1, 5)
            time.sleep(min(15, 1 + 2 * self.failures))
            with self.lock:
                if not self.viewers:
                    return

    def _one_session(self) -> bool:
        try:
            proc = self.popen(ffmpeg_command(self.url), stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        except OSError as err:
            self.error = str(err)
            return False
        self.proc = proc
        self.last_data = time.monotonic()
        stop = threading.Event()

        def watchdog():
            while not stop.wait(2):
                stalled = time.monotonic() - self.last_data > STALL_SECONDS
                if stalled or self._idle():
                    if stalled:
                        LOGGER.warning('camera %s: no video for %ss, reconnecting', self.key, STALL_SECONDS)
                    try:
                        proc.kill()
                    except Exception:
                        pass
                    return
        threading.Thread(target=watchdog, daemon=True).start()

        boxes = Mp4Boxes()
        frags = 0
        try:
            while True:
                chunk = proc.stdout.read(65536) if proc.stdout else b''
                if not chunk:
                    break
                self.last_data = time.monotonic()
                for kind, data in boxes.feed(chunk):
                    if kind == 'init':
                        with self.lock:
                            self.init = data
                        self._broadcast(data)
                    else:
                        frags += 1
                        with self.lock:
                            self.last_frag = data
                        self._broadcast(data)
        except Exception as err:
            LOGGER.warning('camera %s: stream error: %s', self.key, err)
        finally:
            stop.set()
            try:
                proc.kill()
            except Exception:
                pass
            try:
                err_text = (proc.stderr.read() or b'').decode('utf-8', 'ignore').strip() if proc.stderr else ''
            except Exception:
                err_text = ''
            if err_text:
                self.error = err_text[-300:]
                LOGGER.warning('camera %s: ffmpeg: %s', self.key, self.error)
            try:
                proc.wait(timeout=3)
            except Exception:
                pass
            self.proc = None
        return frags > 0


_STREAMS: dict[str, LiveStream] = {}
_STREAMS_LOCK = threading.Lock()


def stream_for(key: str, rtsp_url: str) -> LiveStream:
    with _STREAMS_LOCK:
        live = _STREAMS.get(key)
        if live is None or live.url != rtsp_url:
            live = LiveStream(key, rtsp_url)
            _STREAMS[key] = live
        return live


def watch(live: LiveStream, *, wait_seconds: float = 15):
    """Yields MP4 bytes for one viewer until the stream ends or the viewer leaves."""
    viewer = live.join()
    try:
        while True:
            try:
                item = viewer.q.get(timeout=wait_seconds)
            except queue.Empty:
                return            # nothing from the camera: the player reconnects
            if item is None:
                return
            yield item
    finally:
        live.leave(viewer)


def status() -> list[dict]:
    with _STREAMS_LOCK:
        streams = list(_STREAMS.values())
    return [{'key': s.key, 'viewers': len(s.viewers), 'running': bool(s.thread and s.thread.is_alive()),
             'error': s.error} for s in streams]
