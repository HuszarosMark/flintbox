"""Generate the program icons: flintbox.ico, flintbox-rag.ico, flintbox-dataprep.ico, flintbox-modelbuilder.ico, flintbox-serve.ico (neutral rounded square with an F;
the small corner mark tells the programs apart)."""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
MARKS = {"flintbox.ico": (122, 162, 214), "flintbox-rag.ico": (109, 187, 138), "flintbox-dataprep.ico": (84, 178, 186),
         "flintbox-modelbuilder.ico": (209, 166, 74), "flintbox-serve.ico": (196, 122, 168)}
S = 256
font = None
for f in ("segoeuisb.ttf", "seguisb.ttf", "arialbd.ttf"):
    try:
        font = ImageFont.truetype(f, 150); break
    except OSError:
        pass
font = font or ImageFont.load_default()
for name, rgb in MARKS.items():
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, S - 8, S - 8), radius=56, fill=(38, 38, 42, 255), outline=(78, 78, 84, 255), width=4)
    bb = d.textbbox((0, 0), "F", font=font)
    d.text(((S - bb[2] - bb[0]) / 2, (S - bb[3] - bb[1]) / 2 - 4), "F", font=font, fill=(232, 232, 234, 255))
    big = name != "flintbox.ico"
    r = (S - 90, S - 90, S - 50, S - 50) if big else (S - 74, S - 74, S - 54, S - 54)
    d.rectangle(r, fill=(*rgb, 255))
    img.save(HERE / name, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print(HERE / name)
