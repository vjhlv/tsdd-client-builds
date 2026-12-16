#!/usr/bin/env python3
"""跨平台无损 SVG -> Pillow RGBA 渲染工具"""
import io
from pathlib import Path
from PIL import Image
import resvg_py


def render_svg_rgba(svg_path: Path, size: int = 1024) -> Image.Image:
    svg_text = svg_path.read_text(encoding="utf-8")
    png_bytes = resvg_py.svg_to_bytes(svg_string=svg_text, width=size, height=size)
    img = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    if img.size != (size, size):
        img = img.resize((size, size), Image.LANCZOS)
    return img
