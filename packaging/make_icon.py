"""Generate packaging/flintbox.ico (neutral rounded square with a K)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

out = Path(__file__).with_name("flintbox.ico")
S = 256
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill=(38, 38, 42, 255), outline=(78, 78, 84, 255), width=4)
font = None
for f in ("segoeuisb.ttf", "seguisb.ttf", "arialbd.ttf"):
    try:
        font = ImageFont.truetype(f, 150); break
    except OSError:
        pass
font = font or ImageFont.load_default()
bb = d.textbbox((0, 0), "K", font=font)
d.text(((S - bb[2] - bb[0]) / 2, (S - bb[3] - bb[1]) / 2 - 4), "K", font=font, fill=(232, 232, 234, 255))
d.rectangle((S - 74, S - 74, S - 54, S - 54), fill=(122, 162, 214, 255))
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print(out)
