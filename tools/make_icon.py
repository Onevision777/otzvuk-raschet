"""Сборка app.ico из знака web/mark.svg.

Знак хранится в одном месте — векторном SVG. Иконка собирается из него,
поэтому правка знака не требует правки кода.

Запуск: python tools\\make_icon.py
"""

from __future__ import annotations

import io
import struct
import subprocess
import tempfile
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SVG = ROOT / "web" / "mark.svg"
ICO = ROOT / "app.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256)

EDGE_CANDIDATES = (
    Path("C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe"),
    Path("C:/Program Files/Microsoft/Edge/Application/msedge.exe"),
)


def find_edge() -> Path:
    for path in EDGE_CANDIDATES:
        if path.exists():
            return path
    raise SystemExit(
        "Не найден Microsoft Edge. Он нужен, чтобы отрисовать SVG в растр.\n"
        "Альтернатива: взять готовый app.ico из репозитория."
    )


def render(edge: Path, svg_text: str, size: int) -> Image.Image:
    """Отрисовать знак в PNG нужного размера через headless Edge."""
    html = (
        '<!doctype html><html><head><meta charset="utf-8">'
        "<style>html,body{margin:0;padding:0;background:transparent;overflow:hidden}"
        "svg{display:block}</style></head><body>"
        + svg_text.replace('width="256"', f'width="{size}"', 1)
        .replace('height="256"', f'height="{size}"', 1)
        + "</body></html>"
    )
    with tempfile.TemporaryDirectory() as tmp:
        page = Path(tmp) / "page.html"
        page.write_text(html, encoding="utf-8")
        shot = Path(tmp) / "shot.png"
        subprocess.run(
            [
                str(edge), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                "--force-device-scale-factor=1", "--default-background-color=00000000",
                f"--window-size={size},{size}", f"--screenshot={shot}", page.as_uri(),
            ],
            capture_output=True,
            timeout=120,
        )
        if not shot.exists():
            raise SystemExit(f"Не удалось отрисовать {size} px")
        return Image.open(shot).convert("RGBA")


def build_ico(images: dict[int, Image.Image], target: Path) -> None:
    entries: list[tuple[int, bytes]] = []
    for size in sorted(images):
        img = images[size]
        if size >= 256:
            buf = io.BytesIO()
            img.save(buf, format="PNG", optimize=True)
            entries.append((size, buf.getvalue()))
            continue

        rgba = img.tobytes()
        bgra = bytearray(len(rgba))
        bgra[0::4] = rgba[2::4]
        bgra[1::4] = rgba[1::4]
        bgra[2::4] = rgba[0::4]
        bgra[3::4] = rgba[3::4]

        rows = [bytes(bgra[y * size * 4:(y + 1) * size * 4]) for y in range(size)]
        xor = b"".join(reversed(rows))
        stride = ((size + 31) // 32) * 4
        and_mask = b"\x00" * (stride * size)
        entries.append((
            size,
            struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(xor), 0, 0, 0, 0)
            + xor + and_mask,
        ))

    header = struct.pack("<HHH", 0, 1, len(entries))
    offset = 6 + 16 * len(entries)
    table = bytearray()
    payload = bytearray()
    for size, data in entries:
        dim = 0 if size >= 256 else size
        table.extend(struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
        payload.extend(data)
    target.write_bytes(header + bytes(table) + bytes(payload))


def main() -> None:
    if not SVG.exists():
        raise SystemExit(f"Нет знака: {SVG}")
    edge = find_edge()
    svg_text = SVG.read_text(encoding="utf-8")

    images = {size: render(edge, svg_text, size) for size in SIZES}
    build_ico(images, ICO)
    print(f"Иконка собрана: {ICO} ({ICO.stat().st_size // 1024} КБ)")
    print(f"Размеры: {', '.join(str(s) for s in SIZES)}")


if __name__ == "__main__":
    main()
