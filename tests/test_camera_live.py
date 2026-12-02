"""The shared live camera stream: one camera connection for every viewer."""
import io
import struct
import threading
import time

from app.services import camera_live


def box(kind: bytes, payload: bytes = b'') -> bytes:
    return struct.pack('>I4s', 8 + len(payload), kind) + payload


INIT = box(b'ftyp', b'isom') + box(b'moov', b'x' * 20)
FRAG1 = box(b'moof', b'1') + box(b'mdat', b'a' * 50)
FRAG2 = box(b'moof', b'2') + box(b'mdat', b'b' * 50)


def test_boxes_split_into_init_and_whole_fragments_even_in_tiny_chunks():
    data = INIT + FRAG1 + FRAG2
    parser = camera_live.Mp4Boxes()
    out = []
    for i in range(0, len(data), 3):
        out.extend(parser.feed(data[i:i + 3]))
    assert out == [('init', INIT), ('frag', FRAG1), ('frag', FRAG2)]


def test_ffmpeg_copies_the_video_instead_of_re_encoding():
    cmd = camera_live.ffmpeg_command('rtsp://cam/x')
    assert cmd[cmd.index('-c:v') + 1] == 'copy'
    assert 'frag_keyframe' in cmd[cmd.index('-movflags') + 1]
    assert cmd[cmd.index('-rtsp_transport') + 1] == 'tcp'


class FakeProc:
    """ffmpeg stand-in: hands out the bytes given, then waits until killed."""
    started = 0

    def __init__(self, data: bytes, hold: threading.Event):
        FakeProc.started += 1
        self.data = io.BytesIO(data)
        self.hold = hold
        self.killed = threading.Event()
        proc = self

        class Out:
            def read(self, n):
                chunk = proc.data.read(n)
                if chunk:
                    return chunk
                proc.killed.wait(5)
                return b''
        self.stdout = Out()
        self.stderr = io.BytesIO(b'')

    def kill(self):
        self.killed.set()

    def wait(self, timeout=None):
        return 0


def test_many_viewers_share_one_camera_connection(monkeypatch):
    FakeProc.started = 0
    hold = threading.Event()
    live = camera_live.LiveStream('cam:sub', 'rtsp://cam', popen=lambda *a, **k: FakeProc(INIT + FRAG1, hold))
    a = live.join()
    first = [a.q.get(timeout=2), a.q.get(timeout=2)]
    assert first == [INIT, FRAG1]
    b = live.join()                                  # joins late: gets the init and newest fragment at once
    assert [b.q.get(timeout=2), b.q.get(timeout=2)] == [INIT, FRAG1]
    assert FakeProc.started == 1
    live.leave(a)
    live.leave(b)
    live.proc.kill()


def test_a_stalled_camera_is_reconnected(monkeypatch):
    monkeypatch.setattr(camera_live, 'STALL_SECONDS', 0.5)
    FakeProc.started = 0
    hold = threading.Event()
    live = camera_live.LiveStream('cam:main', 'rtsp://cam', popen=lambda *a, **k: FakeProc(INIT + FRAG1, hold))
    viewer = live.join()
    assert viewer.q.get(timeout=2) == INIT
    assert viewer.q.get(timeout=2) == FRAG1
    assert viewer.q.get(timeout=6) is None           # stalled: viewers are told to reconnect
    deadline = time.time() + 6
    while FakeProc.started < 2 and time.time() < deadline:
        live.join()
        time.sleep(0.2)
    assert FakeProc.started >= 2


def test_a_slow_viewer_skips_ahead_instead_of_lagging():
    v = camera_live.Viewer()
    for i in range(camera_live.VIEWER_QUEUE + 5):
        v.push(f'f{i}'.encode())
    assert v.q.qsize() < camera_live.VIEWER_QUEUE
