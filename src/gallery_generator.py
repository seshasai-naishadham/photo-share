"""Generate static gallery assets and image thumbnails."""

import html
import json
import shutil
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageOps
from pillow_heif import register_heif_opener

from src.config import ROOT

TEMPLATES = ROOT / "gallery" / "templates"


def build_gallery(
    photos: list[Path], title: str, created: datetime, output: Path
) -> dict[str, str]:
    """Write site files and return original object keys mapped to display names."""
    register_heif_opener()
    (output / "originals").mkdir(parents=True)
    (output / "thumbs").mkdir()
    (output / "previews").mkdir()
    entries = []
    originals = {}
    for number, photo in enumerate(photos, start=1):
        key = f"originals/{number:06d}{photo.suffix.lower()}"
        thumb = f"thumbs/{number:06d}.jpg"
        preview = f"previews/{number:06d}.jpg"
        shutil.copyfile(photo, output / key)
        with Image.open(photo) as image:
            image = ImageOps.exif_transpose(image)
            image.seek(0)
            if image.mode in ("RGBA", "LA") or "transparency" in image.info:
                rgba = image.convert("RGBA")
                background = Image.new("RGB", rgba.size, (25, 28, 38))
                background.paste(rgba, mask=rgba.getchannel("A"))
                image = background
            else:
                image = image.convert("RGB")
            image.thumbnail((480, 480), Image.Resampling.LANCZOS)
            image.save(output / thumb, "JPEG", quality=80, optimize=True)
        display = key
        if photo.suffix.lower() == ".heic":
            with Image.open(photo) as image:
                image = ImageOps.exif_transpose(image).convert("RGB")
                image.thumbnail((2560, 2560), Image.Resampling.LANCZOS)
                image.save(output / preview, "JPEG", quality=88, optimize=True)
            display = preview
        originals[key] = photo.name
        entries.append(
            {
                "name": photo.name,
                "thumbnail": thumb,
                "display": display,
                "original": key,
            }
        )
    index = (TEMPLATES / "index.html").read_text(encoding="utf-8")
    index = index.replace("{{TITLE}}", html.escape(title))
    index = index.replace("{{CREATED}}", html.escape(created.isoformat()))
    index = index.replace("{{COUNT}}", str(len(entries)))
    (output / "index.html").write_text(index, encoding="utf-8")
    (output / "gallery.json").write_text(
        json.dumps(entries, ensure_ascii=True), encoding="utf-8"
    )
    for name in ("styles.css", "script.js"):
        shutil.copyfile(TEMPLATES / name, output / name)
    return originals
