"""Regenerate the icons in src/starling/resources/ from resources/icons/starling.png."""

from pathlib import Path

from PIL import Image

SIZES = [16, 24, 32, 48, 64, 128, 256]
PHOTO_SIZE = 256

root = Path(__file__).parent.parent
src = root / "resources" / "icons" / "starling.png"
# The icons ship inside the package so importlib.resources finds them in an editable
# install and in a built wheel alike. The 1024px source stays out of the wheel.
dst = root / "src" / "starling" / "resources" / "starling.ico"
dst.parent.mkdir(parents=True, exist_ok=True)

img = Image.open(src).convert("RGBA")
frames = [img.resize((s, s), Image.Resampling.LANCZOS) for s in SIZES]
img.save(dst, format="ICO", sizes=[(s, s) for s in SIZES], append_images=frames)
print(f"Saved {dst} ({dst.stat().st_size:,} bytes, {len(SIZES)} sizes: {SIZES})")

# Tk's iconphoto (macOS and Linux) cannot read the .ico.
photo = dst.with_suffix(".png")
resized = img.resize((PHOTO_SIZE, PHOTO_SIZE), Image.Resampling.LANCZOS)
resized.save(photo, format="PNG", optimize=True)
print(f"Saved {photo} ({photo.stat().st_size:,} bytes, {PHOTO_SIZE}x{PHOTO_SIZE})")
