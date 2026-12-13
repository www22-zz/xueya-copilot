"""生成 task-26 图像理解验证用的小图（合成题面，不含真实用户资料）。

用仓库自带依赖环境运行（Pillow 在 DSH 运行时，不在 .venv）：
  <bundled python> scripts/r7/make_verify_image.py
输出：.tmp/media-verify/inputs/arithmetic.png
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / ".tmp" / "media-verify" / "inputs"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    target = OUT / "arithmetic.png"
    image = Image.new("RGB", (380, 150), "white")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 64)
    text = "3 + 4 = ?"
    box = draw.textbbox((0, 0), text, font=font)
    width, height = box[2] - box[0], box[3] - box[1]
    draw.text(((380 - width) / 2 - box[0], (150 - height) / 2 - box[1]), text, fill="black", font=font)
    image.save(target)
    print(f"{target} bytes={target.stat().st_size}")


if __name__ == "__main__":
    main()
