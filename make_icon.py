"""アプリアイコン（icon.ico / icon.png）を作る。開発時に一度だけ実行: python -m assist_hearing.make_icon"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT = Path(__file__).resolve().parent
S = 1024


def draw() -> Image.Image:
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # 背景: 角丸の縦グラデーション（濃紺 → 青）
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    top, bottom = (20, 52, 92), (38, 120, 186)
    for y in range(S):
        t = y / (S - 1)
        gd.line([(0, y), (S, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)) + (255,))
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle([40, 40, S - 40, S - 40], radius=210, fill=255)
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    # 吹き出し（白）
    d.rounded_rectangle([170, 190, 854, 700], radius=150, fill=(255, 255, 255, 255))
    d.polygon([(300, 660), (250, 860), (470, 690)], fill=(255, 255, 255, 255))

    # 「?」
    font = ImageFont.truetype("C:/Windows/Fonts/arialbd.ttf", 470)
    box = d.textbbox((0, 0), "?", font=font)
    w, h = box[2] - box[0], box[3] - box[1]
    d.text((512 - w / 2 - box[0], 445 - h / 2 - box[1]), "?", font=font, fill=(20, 52, 92, 255))

    # チェックの丸バッジ（右下・金色）
    cx, cy, r = 760, 760, 170
    d.ellipse([cx - r - 18, cy - r - 18, cx + r + 18, cy + r + 18], fill=(255, 255, 255, 255))
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(243, 166, 35, 255))
    d.line([(cx - 85, cy + 5), (cx - 22, cy + 70), (cx + 92, cy - 62)], fill=(255, 255, 255, 255), width=50,
           joint="curve")
    return img


if __name__ == "__main__":
    big = draw()
    big.resize((256, 256), Image.LANCZOS).save(OUT / "icon.png")
    big.resize((256, 256), Image.LANCZOS).save(
        OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icon.ico / icon.png を作成しました")
