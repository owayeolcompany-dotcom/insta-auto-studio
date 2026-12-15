"""노래 모음(플레이리스트) 캐러셀의 곡 장을 짧은 영상으로 만든다.

화면: 완성된 카드 그림이 아주 천천히 커지고, 오른쪽 위에서 LP판이 돈다.
소리: 넣지 않는다(무음 트랙). 음악은 게시할 때 인스타 앱의 [음악 추가]로 붙인다.
상업 음원을 내려받거나 잘라 넣지 않는다(저작권).
"""
from __future__ import annotations

from pathlib import Path

SECONDS = 15
FPS = 30
DISC = 230  # LP판 지름(px)


def vinyl(path: Path, size: int = DISC) -> Path:
    """돌아가는 것이 보이도록 홈·반사광·가운데 라벨이 있는 LP판 그림(투명 배경)."""
    from PIL import Image, ImageDraw

    big = size * 4  # 크게 그린 뒤 줄여 테두리를 매끄럽게
    im = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse((0, 0, big - 1, big - 1), fill=(18, 18, 20, 255))
    for r in range(big // 2 - 12, big // 6, -14):  # 홈
        c = big // 2
        d.ellipse((c - r, c - r, c + r, c + r), outline=(40, 40, 44, 255), width=3)
    c = big // 2
    d.pieslice((0, 0, big - 1, big - 1), 300, 330, fill=(70, 70, 78, 255))  # 반사광(돌아가는 게 보이게)
    d.pieslice((0, 0, big - 1, big - 1), 120, 150, fill=(55, 55, 62, 255))
    lab = big // 6
    d.ellipse((c - lab, c - lab, c + lab, c + lab), fill=(229, 57, 53, 255))
    d.rectangle((c - lab // 2, c - 6, c + lab // 2, c + 6), fill=(255, 255, 255, 200))  # 라벨 표시
    hole = big // 40
    d.ellipse((c - hole, c - hole, c + hole, c + hole), fill=(0, 0, 0, 0))
    im.resize((size, size), Image.Resampling.LANCZOS).save(path)
    return path


def make(card: Path, dest: Path, seconds: int = SECONDS) -> Path:
    """카드 한 장(1080x1350 JPG)을 무음 mp4로 만든다."""
    from core.comfort_reels import _run_ffmpeg_cmd

    card, dest = Path(card), Path(dest)
    disc = vinyl(dest.with_suffix(".disc.png"))
    frames = seconds * FPS
    graph = (
        f"[0:v]scale=1080:1350,zoompan=z='1+0.05*on/{frames}':d=1:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1350:fps={FPS}[bg];"
        "[1:v]format=rgba,rotate=a='2*PI*t/3':c=none:ow=iw:oh=ih[disc];"
        "[bg][disc]overlay=W-w-36:36:shortest=1,format=yuv420p[v]"
    )
    try:
        _run_ffmpeg_cmd([
            "-loop", "1", "-framerate", str(FPS), "-t", str(seconds), "-i", str(card),
            "-loop", "1", "-framerate", str(FPS), "-t", str(seconds), "-i", str(disc),
            "-f", "lavfi", "-t", str(seconds), "-i", "anullsrc=r=44100:cl=stereo",
            "-filter_complex", graph, "-map", "[v]", "-map", "2:a",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", "-shortest", str(dest),
        ], 180, "곡 장 영상 만들기")
    finally:
        disc.unlink(missing_ok=True)
    return dest


def make_all(folder: Path, count: int, progress=None) -> list[Path]:
    """표지(1장)와 마무리(마지막 장)는 사진 그대로 두고, 곡 장(2장~끝 앞 장)만 영상으로 만든다."""
    folder = Path(folder)
    out = []
    for n in range(2, count):
        card = folder / f"{n:02d}.jpg"
        if not card.is_file():
            continue
        if progress:
            progress(f"곡 장 영상 만드는 중 {n - 1}/{count - 2}")
        out.append(make(card, folder / f"{n:02d}_영상.mp4"))
    return out
