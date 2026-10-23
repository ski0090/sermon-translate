"""영상 분석(ports.VideoAnalyzer): 영상 정보, 자막 영역 찾기, 자막이 바뀌는 순간 찾기, 성경 구절 상자 찾기, 장면 그림.
외부로 아무것도 보내지 않는다. ffmpeg로 자막 영역만 디코딩하고 numpy로 글자 마스크를 비교한다."""
import json
import os
import subprocess

import numpy as np
from PIL import Image

from ...domain.captions import even_roi

FPS = 4                 # 초당 비교 횟수
BRIGHT, DARK = 175, 70  # 밝은 글자(R,G 모두) / 검은 테두리 밝기 기준
MIN_TEXT_PX = 150       # 이보다 적으면 글자 없음
CHANGE_RATIO = 0.4      # 마스크 차이 비율이 이보다 크면 새 자막
DEBOUNCE = 2            # 바뀐 상태가 이 프레임 수만큼 이어져야 인정
MAX_KEEP = 40           # 대표 그림 선택용으로 보관하는 프레임 수
MIN_BAND_SHARE = 0.2    # 자막 띠로 볼 최소 글자량(강한 띠들 전체 대비)
BAND_TH = 0.3           # 부드럽게 한 줄별 글자량이 최고치의 이만큼을 넘어야 띠 후보
BAND_EDGE = 0.25        # 띠의 위아래 끝: 원래 글자량이 띠 최고치의 이만큼을 넘는 줄까지
STATIC_RATIO = 0.1      # 바뀐 양/글자량이 이보다 작은 줄은 늘 떠 있는 것(플레이어 막대, 테두리)
MIN_LINE = 0.025        # 자막 띠의 실제 글자 높이가 화면 높이의 이만큼은 되어야 한다(가는 선 제외)
VERSE_TOP = 0.5         # 성경 구절 상자를 찾는 영역의 위 끝(화면 높이 대비). 아래 끝은 자막 영역의 아래 끝
VERSE_MIN_PX = 800      # 구절 상자로 볼 최소 글자량(640x360 기준, 화면 넓이에 비례). 장절과 본문 두 줄이면 1,300~3,400
VERSE_BLACK = 25        # 장절 띠의 바탕으로 볼 아주 검은 픽셀의 밝기
VERSE_STRIP = 0.02      # 바탕이 거의 새까만 글자 줄(장절 띠)이 화면 높이의 이만큼은 있어야 구절 상자로 본다
VERSE_MIN_DUR = 1.5     # 이보다 짧게 보인 구절 상자는 버린다(넘어가는 순간이거나 읽지 않고 잠깐 다시 띄운 것)
VERSE_PAD = 8           # 구절 그림은 글자 줄 위아래로 이만큼 더 자른다


def probe(video):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", video],
                         capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    info = json.loads(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    num, den = v["r_frame_rate"].split("/")
    return {"duration": float(info["format"]["duration"]), "width": int(v["width"]), "height": int(v["height"]),
            "fps": float(num) / float(den), "has_audio": any(s["codec_type"] == "audio" for s in info["streams"])}


def _frames(video, roi, fps, start=0.0, dur=None):
    """ROI를 rgb24 프레임으로 하나씩 낸다. (t, HxWx3 uint8)"""
    w, h = roi["w"], roi["h"]
    cmd = ["ffmpeg", "-v", "error", "-nostdin"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", video]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    # format을 crop보다 먼저 둔다. yuv420p 상태에서 홀수 높이로 자르면 ffmpeg가 높이를 줄여 버려 프레임 크기가 어긋난다.
    cmd += ["-vf", f"fps={fps},format=rgb24,crop={w}:{h}:{roi['x']}:{roi['y']}", "-f", "rawvideo", "pipe:1"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10 ** 7)
    n = w * h * 3
    i = 0
    try:
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                break
            yield start + i / fps, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            i += 1
    finally:
        p.stdout.close()
        p.wait()


def text_mask(rgb):
    """밝은 글자(흰색 또는 노란색) 중 바로 옆에 검은 테두리가 있는 픽셀만 글자로 본다."""
    g = rgb.mean(axis=2)
    bright = (rgb[..., 0] > BRIGHT) & (rgb[..., 1] > BRIGHT)
    dark = g < DARK
    # 위아래·좌우 2픽셀 안에 검은 테두리가 있는지 본다. np.roll은 반대쪽 끝으로 넘어가서(아래쪽 검은 띠가 맨 윗줄의
    # 테두리로 잡히는 등) 가짜 글자가 생기므로 넘어가지 않게 민다.
    near_dark = dark.copy()
    for d in (1, 2):
        near_dark[d:] |= dark[:-d]
        near_dark[:-d] |= dark[d:]
        near_dark[:, d:] |= dark[:, :-d]
        near_dark[:, :-d] |= dark[:, d:]
    return bright & near_dark


def yellow_ratio(rgb, mask=None):
    """글자 픽셀 중 노란색(가사) 비율."""
    if mask is None:
        mask = text_mask(rgb)
    r, b = rgb[..., 0].astype(int), rgb[..., 2].astype(int)
    yellow = mask & (b < 140) & (r - b > 80)
    return float(yellow.sum()) / max(int(mask.sum()), 1)


def _diff(a, b):
    return (a ^ b).sum() / max((a | b).sum(), 1)


def _band_rows(video, info, y0):
    """아래쪽(y0부터)의 줄별 글자량(seen)과 이어진 두 화면 사이에 바뀐 양(change).
    영상 전체의 키프레임만 풀어 빠르게 훑는다. 키프레임이 너무 적으면 다섯 지점을 1초에 한 장씩 본다."""
    H, W = info["height"], info["width"]
    h = H - y0
    seen, change = np.zeros(h), np.zeros(h)

    def add(frames):
        prev, n = None, 0
        for f in frames:
            m = text_mask(f)
            if m.sum() >= MIN_TEXT_PX:
                seen[:] += m.sum(axis=1)
            if prev is not None:
                change[:] += (m ^ prev).sum(axis=1)
            prev, n = m, n + 1
        return n

    def keyframes():
        p = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-skip_frame", "nokey", "-i", video, "-vf",
                              f"format=rgb24,crop={W}:{h}:0:{y0}", "-fps_mode", "passthrough", "-f", "rawvideo", "pipe:1"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10 ** 7)
        try:
            while True:
                buf = p.stdout.read(W * h * 3)
                if len(buf) < W * h * 3:
                    break
                yield np.frombuffer(buf, np.uint8).reshape(h, W, 3)
        finally:
            p.stdout.close()
            p.wait()
    if add(keyframes()) < 30:
        seen[:], change[:] = 0, 0
        total = float(info.get("duration") or 0)
        roi = {"x": 0, "y": y0, "w": W, "h": h}
        for frac in (0.15, 0.35, 0.55, 0.75, 0.9):
            add(f for _, f in _frames(video, roi, 1, max(0.0, min(total * frac, total - 60)), 60))
    return seen, change


def detect_band(video, info):
    """자막 영역(가로 띠)을 찾는다.
    - 영상 전체를 훑어 줄마다 글자량을 모은다(앞부분에 자막이 없거나 다른 영상도 있다).
    - 늘 떠 있어 바뀌지 않는 줄(웹 플레이어 막대, 테두리)은 뺀다.
    - 글자 한 줄 높이로 부드럽게 한 뒤 강한 띠 가운데 가장 아래쪽을 고른다. 가끔 뜨는 성경 구절 상자는 자막보다
      약해서 빠지고, 밝지만 가는 선(진행 막대)은 실제 글자 높이가 모자라 빠진다.
    - 고른 띠 안에서 원래 글자량으로 위아래 끝을 정하고 여백을 둔다."""
    H, W = info["height"], info["width"]
    y0 = int(H * 0.55)
    seen, change = _band_rows(video, info, y0)
    rows = seen.copy()
    rows[change / np.maximum(seen, 1) < STATIC_RATIO] = 0
    if rows.sum() == 0:
        rows = seen
    if rows.sum() == 0:
        return {"x": 0, "y": int(H * 0.7), "w": W, "h": H - int(H * 0.7)}
    w = max(5, int(H * 0.04))  # 글자 한 줄쯤의 높이
    sm = np.convolve(rows, np.ones(w) / w, mode="same")
    ys = np.where(sm > sm.max() * BAND_TH)[0]
    groups = np.split(ys, np.where(np.diff(ys) > 12)[0] + 1)

    def core(g):  # 띠 안에서 원래 글자량이 띠 최고치의 BAND_EDGE배를 넘는 줄들
        a, b = max(0, int(g[0]) - w // 2), min(len(rows), int(g[-1]) + w // 2 + 1)
        part = rows[a:b]
        return a + np.where(part > part.max() * BAND_EDGE)[0]
    big = [g for g in groups if sm[g].sum() >= sm[ys].sum() * MIN_BAND_SHARE and np.ptp(core(g)) + 1 >= H * MIN_LINE]
    c = core((big or groups)[-1])
    top = max(0, int(c[0]) - 9)
    bot = min(H - y0, int(c[-1]) + 12)
    return even_roi({"x": 0, "y": y0 + top, "w": W, "h": bot - top}, W, H)


def _has_text(rgb, m):
    return bool(m.sum() >= MIN_TEXT_PX)


def _verse_like(rgb, m, min_px, min_rows):
    """성경 구절 상자인지: 글자가 넉넉하고, 장절이 적힌 검은 띠(바탕이 거의 새까만 글자 줄)가 있다. 본문 상자는
    반투명이라 밝은 풍경 위에서는 어둡지 않지만 장절 띠는 늘 검다. 풍경 위에 쓴 장소 이름 같은 글은 빠진다."""
    if m.sum() < min_px:
        return False
    black = (rgb.mean(axis=2) < VERSE_BLACK).mean(axis=1) > 0.6
    return int((black & (m.sum(axis=1) >= 3)).sum()) >= min_rows


def _segments(frames, present, progress=None, cancel=None):
    """프레임(t, rgb)을 차례로 보며 글자가 바뀌는 순간을 찾아, 글자가 있는 구간마다 (시작, 끝, 가운데 프레임)을 낸다.
    present(rgb, 글자 마스크): 찾는 글자가 그 프레임에 있는지."""
    cur = None          # 진행 중인 구간: ref 마스크, start, frames, last
    pending = None      # 바뀐 상태 후보: mask, t, count, rgb, has

    def opened(p, t):
        return {"ref": p["mask"], "start": p["t"], "frames": [(p["t"], p["rgb"])], "last": t}

    def closed(c, end_t):
        return c["start"], end_t, c["frames"][len(c["frames"]) // 2][1]

    for i, (t, rgb) in enumerate(frames):
        if cancel and cancel():
            break
        if progress and i % (FPS * 15) == 0:
            progress(t)
        m = text_mask(rgb)
        has = present(rgb, m)
        if cur is None:
            if not has:
                pending = None
                continue
            if pending and pending["has"] and _diff(pending["mask"], m) < CHANGE_RATIO:
                pending["count"] += 1
            else:
                pending = {"mask": m, "t": t, "count": 1, "rgb": rgb, "has": True}
            if pending["count"] >= DEBOUNCE:
                cur = opened(pending, t)
                pending = None
            continue
        if has and _diff(cur["ref"], m) < CHANGE_RATIO:
            cur["last"] = t
            if len(cur["frames"]) < MAX_KEEP:
                cur["frames"].append((t, rgb))
            pending = None
            continue
        # 진행 중인 구간과 다르다: 후보를 세운다
        if pending is None or pending["has"] != has or (has and _diff(pending["mask"], m) >= CHANGE_RATIO):
            pending = {"mask": m, "t": t, "count": 1, "rgb": rgb, "has": has}
        else:
            pending["count"] += 1
        if pending["count"] >= DEBOUNCE:
            yield closed(cur, pending["t"])
            cur = opened(pending, t) if has else None
            pending = None
    if cur is not None:
        yield closed(cur, cur["last"] + 1.0 / FPS)


def scan(video, roi, out_dir, start=0.0, dur=None, progress=None, cancel=None):
    """자막 구간 목록을 돌려준다. 각 항목: start, end, crop(파일 이름), yellow."""
    os.makedirs(out_dir, exist_ok=True)
    segs = []
    for a, b, rgb in _segments(_frames(video, roi, FPS, start, dur), _has_text, progress, cancel):
        name = f"c{len(segs):05d}.jpg"
        Image.fromarray(rgb).save(os.path.join(out_dir, name), quality=90)
        segs.append({"start": round(a, 3), "end": round(b, 3), "crop": name, "yellow": round(yellow_ratio(rgb), 3)})
    return segs


def find_verses(video, roi, info, spans, out_dir, progress=None, cancel=None):
    """자막이 없는 구간(spans)에서 성경 구절 상자(검은 띠의 장절과 그 아래 본문)가 떠 있는 곳을 찾는다.
    자막 영역 위쪽(화면 VERSE_TOP부터 자막 영역 아래 끝까지)을 보고, 구절 한 장마다 글자 줄만 잘라 그림을 남긴다.
    반환: [{start, end, crop, yellow, verse: True}]. progress(0~1)."""
    os.makedirs(out_dir, exist_ok=True)
    H, W = info["height"], info["width"]
    top = int(H * VERSE_TOP)
    region = even_roi({"x": 0, "y": top, "w": W, "h": roi["y"] + roi["h"] - top}, W, H)
    if region["h"] < roi["h"] * 2:  # 자막 영역이 화면 위쪽에 있으면 구절 상자를 찾을 자리가 없다
        return []
    min_px, min_rows = VERSE_MIN_PX * W * H / (640 * 360), H * VERSE_STRIP
    total = sum(s["end"] - s["start"] for s in spans) or 1.0
    done = 0.0
    out = []
    for s in spans:
        if cancel and cancel():
            break
        frames = _frames(video, region, FPS, s["start"], s["end"] - s["start"])
        for a, b, rgb in _segments(frames, lambda rgb, m: _verse_like(rgb, m, min_px, min_rows), cancel=cancel):
            b = min(b, s["end"])
            if b - a < VERSE_MIN_DUR:
                continue
            m = text_mask(rgb)
            rows = np.where(m.sum(axis=1) >= 2)[0]
            crop = rgb[max(0, rows[0] - VERSE_PAD):rows[-1] + VERSE_PAD + 1] if rows.size else rgb
            name = f"v{len(out):05d}.jpg"
            Image.fromarray(crop).save(os.path.join(out_dir, name), quality=90)
            out.append({"start": round(a, 3), "end": round(b, 3), "crop": name,
                        "yellow": round(yellow_ratio(rgb, m), 3), "verse": True})
        done += s["end"] - s["start"]
        if progress:
            progress(done / total)
    return out


def frame(video, t, roi=None):
    """t초 장면(JPEG, 폭 720). roi를 주면 빨간 상자로 표시한다."""
    vf = "scale=720:-2"
    if roi:
        vf = (f"drawbox=x={roi['x']}:y={roi['y']}:w={roi['w']}:h={roi['h']}:color=red@0.9:t=2," + vf)
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{t:.3f}", "-i", video, "-frames:v", "1",
                        "-vf", vf, "-f", "image2", "-c:v", "mjpeg", "-q:v", "4", "pipe:1"], capture_output=True)
    return r.stdout


class FfmpegVideoAnalyzer:
    def probe(self, video):
        return probe(video)

    def detect_band(self, video, info):
        return detect_band(video, info)

    def scan(self, video, roi, out_dir, progress=None, cancel=None):
        return scan(video, roi, out_dir, progress=progress, cancel=cancel)

    def find_verses(self, video, roi, info, spans, out_dir, progress=None, cancel=None):
        return find_verses(video, roi, info, spans, out_dir, progress=progress, cancel=cancel)

    def frame(self, video, t, roi=None):
        return frame(video, t, roi)
