"""End-to-end API smoke test: upload -> analyse -> project -> export."""
import io
import json
import sys
import time
import urllib.parse
import urllib.request
import uuid

BASE = "http://localhost:3000"
EMAIL = "owner@neonclipping.app"
PASSWORD = "neonclipping123"


def main() -> int:
    jar = urllib.request.HTTPCookieProcessor()
    opener = urllib.request.build_opener(jar)

    def call(path, data=None, method=None):
        req = urllib.request.Request(
            BASE + "/api" + path,
            json.dumps(data).encode() if data is not None else None,
            {"Content-Type": "application/json"},
        )
        if method:
            req.get_method = lambda: method
        with opener.open(req, timeout=60) as res:
            return json.loads(res.read() or b"{}")

    call("/auth/login", {"email": EMAIL, "password": PASSWORD})
    content = open("/tmp/nc/src.mp4", "rb").read()
    boundary = "----nc" + uuid.uuid4().hex
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="demo.mp4"\r\n'
        "Content-Type: video/mp4\r\n\r\n"
    ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(
        BASE + "/api/videos/upload?title=" + urllib.parse.quote("Demo upload"),
        body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    vid = json.loads(opener.open(req, timeout=120).read())["video"]
    print("uploaded", vid["id"], vid["duration"], flush=True)

    job = call("/analyze", {"video_id": vid["id"], "clip_count": 3, "duration_preset": "5-15" if False else "15-30"})["job"]
    for _ in range(60):
        j = call("/jobs/" + job["id"])["job"]
        print(j["status"], round(j["progress"], 2), j["stage"], j["error"][:150], flush=True)
        if j["status"] in ("done", "error"):
            break
        time.sleep(1)
    print("result", json.dumps(j.get("result"))[:300], flush=True)
    if j["status"] != "done":
        return 1
    project = call("/projects/" + j["result"]["project_id"])["project"]
    clips = project["clip_list"]
    print("clips", [(c["title"], c["start"], c["end"], c["score"]) for c in clips], flush=True)
    ex = call("/exports", {"clip_ids": [clips[0]["id"]], "quality": "720p"})["job"]
    for _ in range(120):
        s = call("/jobs/" + ex["id"])["job"]
        print("export", s["status"], s["stage"], s["error"][:200], flush=True)
        if s["status"] in ("done", "error"):
            break
        time.sleep(1)
    print("export result", json.dumps(s.get("result"))[:400], flush=True)
    return 0 if s["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
