"""生成程序图标 build/app.ico（256 多尺寸）。

设计：微信式扁平风格——微信绿（#07C160）纯色圆角方块底 + 居中白色 Windows 四格窗格
（无渐变、无投影、无星芒，小尺寸下仍然清晰可辨）。
可用 `python tools/make_icon.py` 重新生成；同时输出 build/app_preview.png 供预览。
"""
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "build"
OUT_DIR.mkdir(parents=True, exist_ok=True)

S = 1024
WECHAT_GREEN = (7, 193, 96)   # 微信绿 #07C160（纯色扁平）
WHITE = (255, 255, 255)

# 1) 微信式纯色圆角方块底（略留透明边距，圆角更大）
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle([32, 32, S - 32, S - 32], radius=224, fill=WECHAT_GREEN + (255,))

# 2) 居中白色 Windows 四格窗格（Windows 11 风格 2×2 等大方格）
GAP = 60
PANE = 244
TOTAL = PANE * 2 + GAP
START = (S - TOTAL) // 2
for row in (0, 1):
    for col in (0, 1):
        x1 = START + col * (PANE + GAP)
        y1 = START + row * (PANE + GAP)
        d.rounded_rectangle([x1, y1, x1 + PANE, y1 + PANE], radius=10, fill=WHITE + (255,))

# 3) 输出预览与多尺寸 ico（256/128/64/48/32/24/16）
img.resize((256, 256), Image.LANCZOS).save(OUT_DIR / "app_preview.png")
img.save(OUT_DIR / "app.ico", sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (24, 24), (16, 16)])
print("icon saved:", OUT_DIR / "app.ico")
