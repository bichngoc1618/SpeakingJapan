import math
import os
from PIL import Image, ImageDraw, ImageFont

# Academic Color Palette (Navy Blue - Slate Gray - Crisp White)
PALETTE = {
    "bg": "#FFFFFF",
    "canvas_tint": "#F8FAFC",
    "navy_dark": "#0F172A",
    "navy": "#1E3A8A",
    "navy_mid": "#1D4ED8",
    "navy_light": "#DBEAFE",
    "navy_soft": "#EFF6FF",
    "slate_dark": "#1E293B",
    "slate": "#334155",
    "slate_mid": "#475569",
    "slate_muted": "#64748B",
    "border": "#CBD5E1",
    "border_strong": "#94A3B8",
    "surface": "#FFFFFF",
    "surface_alt": "#F1F5F9",
    "teal_dark": "#0F766E",
    "teal_soft": "#CCFBF1",
    "teal_bg": "#F0FDFA",
    "amber_dark": "#B45309",
    "amber_soft": "#FEF3C7",
    "amber_border": "#F59E0B",
    "emerald_dark": "#15803D",
    "emerald_soft": "#DCFCE7",
    "rose_dark": "#BE123C",
    "rose_soft": "#FFE4E6",
    "indigo_dark": "#3730A3",
    "indigo_soft": "#E0E7FF",
    "shadow": "#E2E8F0",
}

FONT_DIR = r"C:\Windows\Fonts"


def get_font(size: int, bold: bool = False, mono: bool = False) -> ImageFont.FreeTypeFont:
    if mono:
        candidates = ["consolab.ttf" if bold else "consola.ttf", "courbd.ttf" if bold else "cour.ttf"]
    elif bold:
        candidates = ["segoeuib.ttf", "arialbd.ttf", "tahomabd.ttf"]
    else:
        candidates = ["segoeui.ttf", "arial.ttf", "tahoma.ttf"]
    for name in candidates:
        p = os.path.join(FONT_DIR, name)
        if os.path.exists(p):
            return ImageFont.truetype(p, size=size)
    return ImageFont.load_default()


def text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int]:
    if not text:
        return (0, 0)
    bbox = draw.textbbox((0, 0), text, font=font)
    return (bbox[2] - bbox[0], bbox[3] - bbox[1])


def wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_width: int) -> list[str]:
    lines: list[str] = []
    for raw_line in text.split("\n"):
        raw_line = raw_line.rstrip()
        if not raw_line:
            lines.append("")
            continue
        words = raw_line.split(" ")
        cur = words[0]
        for w in words[1:]:
            cand = f"{cur} {w}"
            if text_size(draw, cand, font)[0] <= max_width:
                cur = cand
            else:
                lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


def draw_wrapped_text(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    fill: str = PALETTE["slate_dark"],
    line_gap: int = 8,
    align: str = "left",
) -> int:
    lines = wrap_text(draw, text, font, max_width)
    cur_y = y
    sample_h = text_size(draw, "Ấg", font)[1]
    for ln in lines:
        if not ln:
            cur_y += sample_h // 2
            continue
        w, _ = text_size(draw, ln, font)
        if align == "center":
            tx = x + (max_width - w) // 2
        elif align == "right":
            tx = x + max_width - w
        else:
            tx = x
        draw.text((tx, cur_y), ln, font=font, fill=fill)
        cur_y += sample_h + line_gap
    return cur_y


def measure_wrapped_height(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont,
    max_width: int,
    line_gap: int = 8,
) -> int:
    lines = wrap_text(draw, text, font, max_width)
    sample_h = text_size(draw, "Ấg", font)[1]
    total = 0
    for ln in lines:
        total += (sample_h // 2) if not ln else (sample_h + line_gap)
    return max(0, total - line_gap)


def create_canvas(width: int, height: int, title: str, subtitle: str, badge: str = "BORU • learnSpeak ĐATN 2026") -> tuple[Image.Image, ImageDraw.ImageDraw, int]:
    img = Image.new("RGB", (width, height), PALETTE["bg"])
    draw = ImageDraw.Draw(img)

    # Outer academic frame
    draw.rectangle([20, 20, width - 21, height - 21], outline=PALETTE["border"], width=2)

    # Top Navy header banner
    header_h = 118
    draw.rectangle([20, 20, width - 21, 20 + header_h], fill=PALETTE["navy_dark"])
    draw.rectangle([20, 20 + header_h - 6, width - 21, 20 + header_h], fill=PALETTE["navy_mid"])

    f_title = get_font(34, bold=True)
    f_sub = get_font(20, bold=False)
    f_badge = get_font(18, bold=True)

    draw.text((56, 36), title, font=f_title, fill="#FFFFFF")
    draw.text((56, 84), subtitle, font=f_sub, fill="#BFDBFE")

    bw, bh = text_size(draw, badge, f_badge)
    bx1 = width - 56 - bw - 32
    by1 = 44
    bx2 = width - 56
    by2 = by1 + bh + 20
    draw.rounded_rectangle([bx1, by1, bx2, by2], radius=12, fill="#1E3A8A", outline="#60A5FA", width=2)
    draw.text((bx1 + 16, by1 + 8), badge, font=f_badge, fill="#EFF6FF")

    return img, draw, 20 + header_h + 24


def draw_card(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    fill: str = "#FFFFFF",
    outline: str = PALETTE["border_strong"],
    radius: int = 16,
    width: int = 2,
    shadow: bool = True,
    header_text: str | None = None,
    header_fill: str = PALETTE["navy"],
    header_text_color: str = "#FFFFFF",
    header_height: int = 46,
    header_font_size: int = 21,
):
    x1, y1, x2, y2 = box
    if shadow:
        draw.rounded_rectangle([x1 + 4, y1 + 5, x2 + 4, y2 + 5], radius=radius, fill=PALETTE["shadow"])
    draw.rounded_rectangle([x1, y1, x2, y2], radius=radius, fill=fill, outline=outline, width=width)
    if header_text:
        draw.rounded_rectangle([x1, y1, x2, y1 + header_height + radius], radius=radius, fill=header_fill)
        draw.rectangle([x1, y1 + header_height, x2, y1 + header_height + radius], fill=fill)
        draw.line([(x1, y1 + header_height), (x2, y1 + header_height)], fill=outline, width=width)
        draw.rounded_rectangle([x1, y1, x2, y2], radius=radius, fill=None, outline=outline, width=width)
        hf = get_font(header_font_size, bold=True)
        tw, th = text_size(draw, header_text, hf)
        draw.text((x1 + 18, y1 + (header_height - th) // 2 - 2), header_text, font=hf, fill=header_text_color)


def draw_arrowhead(draw: ImageDraw.ImageDraw, tip: tuple[float, float], angle: float, size: int = 13, color: str = PALETTE["navy"]):
    tx, ty = tip
    a1 = angle + math.pi * 0.82
    a2 = angle - math.pi * 0.82
    p1 = (tx + size * math.cos(a1), ty + size * math.sin(a1))
    p2 = (tx + size * math.cos(a2), ty + size * math.sin(a2))
    draw.polygon([(tx, ty), p1, p2], fill=color)


def draw_dashed_segment(draw: ImageDraw.ImageDraw, p1: tuple[float, float], p2: tuple[float, float], color: str, width: int = 3, dash: int = 12, gap: int = 8):
    x1, y1 = p1
    x2, y2 = p2
    dist = math.hypot(x2 - x1, y2 - y1)
    if dist < 1:
        return
    ux, uy = (x2 - x1) / dist, (y2 - y1) / dist
    pos = 0.0
    while pos < dist:
        end = min(dist, pos + dash)
        draw.line([(x1 + ux * pos, y1 + uy * pos), (x1 + ux * end, y1 + uy * end)], fill=color, width=width)
        pos += dash + gap


def draw_polyline_arrow(
    draw: ImageDraw.ImageDraw,
    points: list[tuple[int, int]],
    color: str = PALETTE["navy"],
    width: int = 3,
    dashed: bool = False,
    both_ends: bool = False,
    label: str | None = None,
    label_pos: tuple[int, int] | None = None,
    font_size: int = 17,
):
    for i in range(len(points) - 1):
        if dashed:
            draw_dashed_segment(draw, points[i], points[i + 1], color=color, width=width)
        else:
            draw.line([points[i], points[i + 1]], fill=color, width=width)
    if len(points) >= 2:
        x1, y1 = points[-2]
        x2, y2 = points[-1]
        ang = math.atan2(y2 - y1, x2 - x1)
        draw_arrowhead(draw, (x2, y2), ang, size=13, color=color)
        if both_ends:
            fx1, fy1 = points[1]
            fx2, fy2 = points[0]
            ang0 = math.atan2(fy2 - fy1, fx2 - fx1)
            draw_arrowhead(draw, (fx2, fy2), ang0, size=13, color=color)
    if label:
        lf = get_font(font_size, bold=True)
        lw, lh = text_size(draw, label, lf)
        if label_pos is None:
            mid_idx = (len(points) - 1) // 2
            mx = (points[mid_idx][0] + points[mid_idx + 1][0]) // 2
            my = (points[mid_idx][1] + points[mid_idx + 1][1]) // 2
        else:
            mx, my = label_pos
        pad_x, pad_y = 10, 5
        draw.rounded_rectangle(
            [mx - lw // 2 - pad_x, my - lh // 2 - pad_y, mx + lw // 2 + pad_x, my + lh // 2 + pad_y],
            radius=8,
            fill="#FFFFFF",
            outline=color,
            width=2,
        )
        draw.text((mx - lw // 2, my - lh // 2 - 2), label, font=lf, fill=color)


def draw_stick_actor(draw: ImageDraw.ImageDraw, cx: int, cy: int, label: str, color: str = PALETTE["navy_dark"]):
    # Head
    r = 22
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill="#EFF6FF", outline=color, width=4)
    # Body
    draw.line([(cx, cy + r), (cx, cy + r + 54)], fill=color, width=4)
    # Arms
    draw.line([(cx - 34, cy + r + 20), (cx + 34, cy + r + 20)], fill=color, width=4)
    # Legs
    draw.line([(cx, cy + r + 54), (cx - 28, cy + r + 96)], fill=color, width=4)
    draw.line([(cx, cy + r + 54), (cx + 28, cy + r + 96)], fill=color, width=4)
    # Label pill below
    f = get_font(20, bold=True)
    draw_wrapped_text(draw, cx - 125, cy + r + 108, label, f, 250, fill=color, line_gap=5, align="center")
