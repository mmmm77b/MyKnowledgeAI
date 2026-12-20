"""生成桌面端图标资源（assets/icon.png + icon.ico）。

用 Pillow 画一个简单的「知识库 + 对话气泡」图标，避免依赖外部设计文件。
用法：.venv\\Scripts\\python.exe desktop\\make_icon.py
"""

from pathlib import Path

from PIL import Image, ImageDraw

ASSETS = Path(__file__).resolve().parent / "assets"


def draw_icon(size=256):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = size // 8
    # 背景圆角方块（深色）
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=r, fill=(31, 35, 40, 255))
    # 对话气泡（白色）
    bx0, by0, bx1, by1 = int(size * 0.18), int(size * 0.22), int(size * 0.82), int(size * 0.66)
    d.rounded_rectangle([bx0, by0, bx1, by1], radius=int(size * 0.08), fill=(255, 255, 255, 255))
    # 气泡尾巴
    d.polygon([
        (int(size * 0.32), by1 - 2),
        (int(size * 0.30), int(size * 0.78)),
        (int(size * 0.46), by1 - 2),
    ], fill=(255, 255, 255, 255))
    # 三条「知识行」
    for i, frac in enumerate((0.30, 0.42, 0.54)):
        y = int(size * frac)
        x0 = int(size * 0.28)
        x1 = int(size * (0.72 - i * 0.08))
        d.rounded_rectangle([x0, y, x1, y + max(4, int(size * 0.045))],
                            radius=int(size * 0.02), fill=(31, 35, 40, 255))
    return img


def main():
    ASSETS.mkdir(parents=True, exist_ok=True)
    img = draw_icon(256)
    img.save(ASSETS / "icon.png")
    img.save(ASSETS / "icon.ico", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icon saved to", ASSETS)


if __name__ == "__main__":
    main()
