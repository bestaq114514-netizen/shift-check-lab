"""A fully local partial-response experiment using a generated four-second test chart."""
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from pathlib import Path
import subprocess
import tempfile
import sys
from urllib.request import Request, ProxyHandler, build_opener
from dataclasses import dataclass, replace
import re

FFMPEG = sys.argv[1] if len(sys.argv) > 1 else "ffmpeg"
local = build_opener(ProxyHandler({}))


@dataclass(frozen=True)
class Segment:
    start: int
    last: int
    length: int
    version: str
    data: bytes


def join_ordered(parts):
    """Validate a single ordered sequence. Reject gaps rather than guessing."""
    result = bytearray()
    for item in parts:
        if not item.version or item.version.startswith("W/") or item.version != parts[0].version:
            raise ValueError("version")
        if item.length != parts[0].length or item.last >= item.length:
            raise ValueError("total")
        if item.start != len(result) or item.start > item.last:
            raise ValueError("position")
        if item.last - item.start + 1 != len(item.data):
            raise ValueError("size")
        result.extend(item.data)
    if not parts or len(result) != parts[0].length:
        raise ValueError("incomplete")
    return bytes(result)


def test_bad_ranges(segments):
    a, b = segments
    cases = [
        ([a], "incomplete"),
        ([a, a], "position"),
        ([a, replace(b, start=b.start + 1, data=b.data[1:])], "position"),
        ([a, replace(b, version='"chart-v2"')], "version"),
        ([a, replace(b, length=b.length + 1)], "total"),
        ([a, replace(b, data=b.data[:-1])], "size"),
    ]
    for invalid, reason in cases:
        try:
            join_ordered(invalid)
        except ValueError as err:
            if str(err) != reason:
                raise
        else:
            raise AssertionError("accepted " + reason)
    print("invalid combinations rejected", len(cases))


def ff(*args):
    return subprocess.run([FFMPEG, "-hide_banner", "-nostdin", *map(str, args)],
                          text=True, encoding="utf8", errors="replace", capture_output=True,
                          timeout=30)


def count_frames(file):
    proc = ff("-v", "error", "-progress", "pipe:1", "-i", file, "-map", "0:v:0",
              "-fps_mode", "passthrough", "-f", "null", "-")
    frames = [int(s.split("=")[1]) for s in proc.stdout.splitlines() if s.startswith("frame=")]
    return frames[-1] if frames else 0, proc.returncode


def duration_title(file):
    return next((s.strip().split(",")[0] for s in ff("-i", file).stderr.splitlines()
                 if "Duration:" in s), "")


with tempfile.TemporaryDirectory() as folder:
    root = Path(folder)
    video = root / "test.mp4"
    proc = ff("-f", "lavfi", "-i", "testsrc2=duration=4:size=320x180:rate=25",
              "-an", "-c:v", "mpeg4", "-q:v", "4", "-bf", "0", "-threads", "1",
              "-movflags", "+faststart", video)
    if proc.returncode:
        raise RuntimeError(proc.stderr)
    full = video.read_bytes()
    boundary = len(full) // 2

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            wanted = self.headers.get("Range")
            first, end = 0, len(full)
            if wanted == f"bytes=0-{boundary-1}":
                end = boundary
            elif wanted == f"bytes={boundary}-":
                first = boundary
            elif wanted is not None:
                return self.send_error(416)
            self.send_response(206 if wanted else 200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("ETag", '"chart-v1"')
            self.send_header("Content-Length", str(end-first))
            if wanted:
                self.send_header("Content-Range", f"bytes {first}-{end-1}/{len(full)}")
            self.end_headers()
            self.wfile.write(full[first:end])

    server = HTTPServer(("127.0.0.1", 0), Handler)
    worker = Thread(target=server.serve_forever, daemon=True)
    worker.start()
    parts = []
    try:
        for title, request in [("full", None), ("head", f"bytes=0-{boundary-1}"),
                               ("tail", f"bytes={boundary}-")]:
            headers = {"Range": request} if request else {}
            obj = Request(f"http://127.0.0.1:{server.server_port}/test.mp4", headers=headers)
            with local.open(obj, timeout=5) as response:
                received = response.read()
                if response.status != (206 if request else 200):
                    raise RuntimeError("unexpected status")
                if len(received) != int(response.headers["Content-Length"]):
                    raise RuntimeError("short transfer")
                if request:
                    match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)",
                                         response.headers.get("Content-Range", ""))
                    if not match:
                        raise ValueError("invalid Content-Range")
                    parts.append(Segment(*map(int, match.groups()),
                                         response.headers.get("ETag", ""), received))
                print(title, response.status, len(received), response.headers.get("Content-Range"))
            if title == "tail":
                break
            file = root / (title + ".mp4")
            file.write_bytes(received)
            n, rc = count_frames(file)
            print(title, duration_title(file), "frames", n, "exit", rc)
            if title == "full":
                if n != 100 or rc or received != full:
                    raise AssertionError("whole-file control failed")
            else:
                if not (0 < n < 100):
                    raise AssertionError("expected a partial decode")
                if not duration_title(file) or duration_title(file) != duration_title(video):
                    raise AssertionError("metadata mismatch")
    finally:
        server.shutdown()
        server.server_close()
        worker.join()
    merged = root / "joined.mp4"
    test_bad_ranges(parts)
    merged.write_bytes(join_ordered(parts))
    n, rc = count_frames(merged)
    print("joined", duration_title(merged), "frames", n)
    if merged.read_bytes() != full or n != 100 or rc:
        raise AssertionError("incorrect reconstruction")
