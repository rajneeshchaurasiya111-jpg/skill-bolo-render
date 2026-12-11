import os
import sys
import math
import subprocess
import argparse
import numpy as np
import cairo
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H = 1920, 1080
FPS = 30

# ==============================================================================
# 1. COLOUR & EASING UTILITIES
# ==============================================================================
def hex_rgb(h, a=1.0):
    h = h.lstrip('#')
    return (int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0, a)

def clamp(v, lo, hi):
    return max(lo, min(hi, v))

def lerp(a, b, t):
    return a + (b - a) * clamp(t, 0.0, 1.0)

def ease_in_out_sine(t):
    t = clamp(t, 0.0, 1.0)
    return -(math.cos(math.pi * t) - 1.0) / 2.0

def ease_out_cubic(t):
    t = clamp(t, 0.0, 1.0)
    return 1.0 - (1.0 - t) ** 3

def surface_to_pil(surf):
    buf = surf.get_data()
    arr = np.ndarray(shape=(surf.get_height(), surf.get_width(), 4), dtype=np.uint8, buffer=buf).copy()
    # Cairo ARGB32 (little-endian BGRA) -> RGBA
    rgba = arr[:, :, [2, 1, 0, 3]]
    return Image.fromarray(rgba, mode='RGBA')

def pil_to_surface(pil_img):
    rgba = np.array(pil_img.convert('RGBA'), dtype=np.uint8)
    bgra = rgba[:, :, [2, 1, 0, 3]].copy()
    surf = cairo.ImageSurface.create_for_data(bgra, cairo.FORMAT_ARGB32, pil_img.width, pil_img.height)
    surf._keepalive = bgra
    return surf

def draw_blurred_layer(ctx, draw_fn, blur_px=0.0):
    if blur_px <= 0.2:
        draw_fn(ctx)
        return
    tmp = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    tctx = cairo.Context(tmp)
    draw_fn(tctx)
    pil = surface_to_pil(tmp).filter(ImageFilter.GaussianBlur(radius=blur_px))
    out_surf = pil_to_surface(pil)
    ctx.save()
    ctx.set_source_surface(out_surf, 0, 0)
    ctx.paint()
    ctx.restore()

# ==============================================================================
# 2. LIGHTING MOOD TABLES (EXACT REFERENCE SPEC @ 1080P)
# ==============================================================================
MOODS = {
    'day_courtyard': {
        'wall': '#D8C7A6', 'floor': '#B5C2CC',
        'char_tint': None, 'char_tint_a': 0.0,
        'rim': '#F2E4C6', 'rim_px': 1.5,
        'shadow_a': 0.45, 'vignette_a': 0.15
    },
    'evening_dusk': {
        'wall': '#6E5438', 'floor': '#302F3B',
        'char_tint': '#3C2218', 'char_tint_a': 0.32,
        'rim': '#E6A96C', 'rim_px': 2.0,
        'shadow_a': 0.55, 'vignette_a': 0.48
    },
    'night_indoor': {
        'wall': '#0E1624', 'floor': '#060A12',
        'char_tint': '#0D1930', 'char_tint_a': 0.56,
        'rim': '#5B7399', 'rim_px': 2.0,
        'shadow_a': 0.65, 'vignette_a': 0.68
    },
    'night_exterior': {
        'wall': '#090E1A', 'floor': '#151E33',
        'char_tint': '#081024', 'char_tint_a': 0.65,
        'rim': '#4E628A', 'rim_px': 1.5,
        'shadow_a': 0.68, 'vignette_a': 0.72
    }
}

def apply_radial_vignette(ctx, strength=0.68):
    if strength <= 0.01:
        return
    pat = cairo.RadialGradient(W * 0.5, H * 0.48, H * 0.25, W * 0.5, H * 0.5, W * 0.68)
    pat.add_color_stop_rgba(0.0, 0.01, 0.015, 0.025, 0.0)
    pat.add_color_stop_rgba(0.65, 0.01, 0.015, 0.025, strength * 0.45)
    pat.add_color_stop_rgba(1.0, 0.005, 0.008, 0.015, strength)
    ctx.save()
    ctx.set_source(pat)
    ctx.rectangle(0, 0, W, H)
    ctx.fill()
    ctx.restore()

# ==============================================================================
# 3. 2-PASS BORDERLESS JOINT & ARTICULATED 5-POSE HAND ENGINE
# ==============================================================================
OUTLINE_COL = '#14100E'
INNER_COL = '#1E1714'

def draw_borderless_limb(ctx, p0, p1, p2, w0, w1, w2, fill_upper, fill_lower, outline_px=3.0):
    """
    2-Pass Borderless Joint Renderer:
    - Pass 1 draws ONLY outer silhouette stroke (#14100E, 3.0px).
    - Pass 2 fills upper segment, lower segment, AND circular elbow/knee cap with stroke=None.
    Result: ZERO dark horizontal cut lines across joints at any angle.
    """
    def trace_capsule(a, b, ra, rb):
        dx, dy = b[0] - a[0], b[1] - a[1]
        ang = math.atan2(dy, dx)
        perp = ang + math.pi / 2.0
        ctx.new_sub_path()
        ctx.arc(a[0], a[1], ra, perp, perp + math.pi)
        ctx.arc(b[0], b[1], rb, perp + math.pi, perp + 2.0 * math.pi)
        ctx.close_path()

    r0, r1, r2 = w0 * 0.5, w1 * 0.5, w2 * 0.5

    # PASS 1: Outer Silhouette Stroke Only
    ctx.save()
    ctx.set_line_width(outline_px * 2.0)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
    trace_capsule(p0, p1, r0, r1)
    ctx.stroke()
    trace_capsule(p1, p2, r1, r2)
    ctx.stroke()
    ctx.restore()

    # PASS 2: Seamless Interior Fills + Joint Cap (NO internal black border)
    ctx.save()
    ctx.set_source_rgba(*hex_rgb(fill_upper, 1.0))
    trace_capsule(p0, p1, r0, r1)
    ctx.fill()

    ctx.set_source_rgba(*hex_rgb(fill_lower, 1.0))
    trace_capsule(p1, p2, r1, r2)
    ctx.fill()

    # Joint overlap cap (matches forearm/shin or sleeve color)
    ctx.set_source_rgba(*hex_rgb(fill_lower, 1.0))
    ctx.arc(p1[0], p1[1], r1 * 0.99, 0, 2.0 * math.pi)
    ctx.fill()
    ctx.restore()

def draw_articulated_hand(ctx, wrist_xy, angle_rad, scale=1.0, skin='#CF925E',
                          hand_pose='relaxed', side='R', view='front'):
    """
    Renders a 5-digit articulated hand (zero mitten blobs) with thumb polarity lock.
    hand_pose: 'relaxed' | 'point' | 'grip' | 'open_shock' | 'fist'
    """
    ctx.save()
    ctx.translate(wrist_xy[0], wrist_xy[1])
    ctx.rotate(angle_rad)
    flip = -1.0 if (side == 'L') else 1.0
    if view == 'back':
        flip *= -1.0
    ctx.scale(scale * flip, scale)

    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)

    # Palm base (overlaps wrist seamlessly)
    def palm_path():
        ctx.new_sub_path()
        ctx.move_to(-11, -4)
        ctx.curve_to(-14, 10, -12, 24, -6, 28)
        ctx.line_to(9, 27)
        ctx.curve_to(14, 21, 13, 8, 10, -4)
        ctx.close_path()

    # Outer stroke + fill for palm
    palm_path()
    ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
    ctx.set_line_width(4.8)
    ctx.stroke_preserve()
    ctx.set_source_rgba(*hex_rgb(skin, 1.0))
    ctx.fill()

    if hand_pose == 'point':
        # Extended index finger pointing along +Y (or angle direction)
        ctx.new_sub_path()
        ctx.move_to(3, 22)
        ctx.line_to(4, 52)
        ctx.arc(7.5, 52, 3.5, math.pi, 0, True)
        ctx.line_to(11, 22)
        ctx.close_path()
        ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
        ctx.set_line_width(4.4)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*hex_rgb(skin, 1.0))
        ctx.fill()

        # 3 curled fingers (middle, ring, pinky)
        for idx, fx in enumerate([-2, -6, -10]):
            ctx.new_sub_path()
            ctx.arc(fx, 26 - idx * 1.5, 4.2, 0, 2 * math.pi)
            ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            ctx.set_line_width(3.6)
            ctx.stroke_preserve()
            ctx.set_source_rgba(*hex_rgb(skin, 1.0))
            ctx.fill()

        # Tucked thumb
        ctx.new_sub_path()
        ctx.move_to(10, 8)
        ctx.curve_to(18, 14, 14, 24, 5, 23)
        ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
        ctx.set_line_width(4.2)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*hex_rgb(skin, 1.0))
        ctx.fill()

    elif hand_pose == 'grip':
        # 4 wrapped fingers across prop shaft (matches 00:06 broom grip)
        for row in range(4):
            fy = 6 + row * 6.5
            ctx.new_sub_path()
            ctx.move_to(-12, fy)
            ctx.line_to(12, fy)
            ctx.arc(12, fy + 3.0, 3.0, -math.pi / 2, math.pi / 2)
            ctx.line_to(-12, fy + 6.0)
            ctx.arc(-12, fy + 3.0, 3.0, math.pi / 2, 3 * math.pi / 2)
            ctx.close_path()
            ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            ctx.set_line_width(4.0)
            ctx.stroke_preserve()
            ctx.set_source_rgba(*hex_rgb(skin, 1.0))
            ctx.fill()
        # Thumb overlapping top finger
        ctx.new_sub_path()
        ctx.move_to(11, 2)
        ctx.curve_to(17, 7, 13, 14, 3, 13)
        ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
        ctx.set_line_width(4.2)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*hex_rgb(skin, 1.0))
        ctx.fill()

    elif hand_pose == 'open_shock':
        # 4 splayed fingers + splayed thumb
        for f_ang, fx, flen in [(-0.28, -9, 20), (-0.09, -3, 24), (0.09, 3, 23), (0.26, 9, 18)]:
            ctx.save()
            ctx.translate(fx, 24)
            ctx.rotate(f_ang)
            ctx.new_sub_path()
            ctx.move_to(-2.8, 0)
            ctx.line_to(-2.4, flen)
            ctx.arc(0, flen, 2.4, math.pi, 0, True)
            ctx.line_to(2.8, 0)
            ctx.close_path()
            ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            ctx.set_line_width(4.0)
            ctx.stroke_preserve()
            ctx.set_source_rgba(*hex_rgb(skin, 1.0))
            ctx.fill()
            ctx.restore()
        # Splayed thumb
        ctx.save()
        ctx.translate(11, 10)
        ctx.rotate(-0.65)
        ctx.new_sub_path()
        ctx.move_to(-3, 0)
        ctx.line_to(-2.5, 16)
        ctx.arc(0, 16, 2.5, math.pi, 0, True)
        ctx.line_to(3, 0)
        ctx.close_path()
        ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
        ctx.set_line_width(4.0)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*hex_rgb(skin, 1.0))
        ctx.fill()
        ctx.restore()

    else:  # 'relaxed' or 'fist'
        f_len = 11 if hand_pose == 'fist' else 19
        for fx in [-8, -2.5, 3, 8.5]:
            ctx.new_sub_path()
            ctx.move_to(fx - 2.5, 24)
            ctx.line_to(fx - 2.2, 24 + f_len)
            ctx.arc(fx, 24 + f_len, 2.2, math.pi, 0, True)
            ctx.line_to(fx + 2.5, 24)
            ctx.close_path()
            ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            ctx.set_line_width(3.8)
            ctx.stroke_preserve()
            ctx.set_source_rgba(*hex_rgb(skin, 1.0))
            ctx.fill()
        # Thumb
        ctx.new_sub_path()
        ctx.move_to(10, 9)
        ctx.curve_to(16, 15, 15, 23, 9, 25)
        ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
        ctx.set_line_width(4.0)
        ctx.stroke_preserve()
        ctx.set_source_rgba(*hex_rgb(skin, 1.0))
        ctx.fill()

    ctx.restore()

# ==============================================================================
# 4. REFERENCE CHARACTER RIGS (NIKHIL & DADI — FRONT & BACK VIEWS)
# ==============================================================================
CHARACTERS = {
    'nikhil': {
        'skin': '#CF925E', 'skin_shadow': '#9E683E',
        'hair': '#181A24', 'hair_hi': '#3A3A46',
        'shirt': '#802E28', 'stripe': '#D8C7B8', 'pants': '#25324A',
        'elder': False, 'saree': False
    },
    'dadi': {
        'skin': '#B88256', 'skin_shadow': '#8C5C38',
        'hair': '#A8A4A6', 'hair_hi': '#CFCBC8',
        'shirt': '#691D1D', 'saree_body': '#D4CCC8', 'saree_border': '#691D1D',
        'saree_gold': '#B5893D', 'bindi': '#A32622',
        'elder': True, 'saree': True
    }
}

def draw_character(ctx, char_id, cx, ground_y, t, scale=1.0, view='front',
                   expr='neutral', viseme='closed', arm_l=(18, 22), arm_r=(-18, -22),
                   hand_l='relaxed', hand_r='relaxed', mood='day_courtyard'):
    """
    Renders full hierarchical 2D cutout puppet with:
    - Floor contact shadow (10px blur, scaleY 0.22)
    - 2-pass borderless joints (zero black cut lines)
    - Dual 'front' and 'back' views
    - 5-frame natural blinks & fear pupil constriction
    - Alpha-masked anti-sticker night tinting
    """
    spec = CHARACTERS[char_id]
    m = MOODS[mood]

    # Floor Contact Shadow (Z: 40)
    ctx.save()
    ctx.translate(cx, ground_y)
    ctx.scale(1.0, 0.22)
    sh_grad = cairo.RadialGradient(0, 0, 8 * scale, 0, 0, 95 * scale)
    sh_grad.add_color_stop_rgba(0.0, 0.04, 0.035, 0.03, m['shadow_a'])
    sh_grad.add_color_stop_rgba(1.0, 0.04, 0.035, 0.03, 0.0)
    ctx.set_source(sh_grad)
    ctx.arc(0, 0, 95 * scale, 0, 2 * math.pi)
    ctx.fill()
    ctx.restore()

    # Render character into isolated group for anti-sticker lighting tint
    char_surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    c = cairo.Context(char_surf)
    c.set_line_join(cairo.LINE_JOIN_ROUND)
    c.set_line_cap(cairo.LINE_CAP_ROUND)

    # Idle breathing & subtle head bob
    breath = 1.0 + 0.012 * (0.5 - 0.5 * math.cos(2.0 * math.pi * t / 3.2))
    head_bob = -2.5 * math.sin(2.0 * math.pi * (t - 0.3) / 3.2)

    c.save()
    c.translate(cx, ground_y)
    c.scale(scale, scale)

    # Proportions (1:4.8 head-to-body ratio, total height ~540px at scale=1.0)
    head_h = 112.0
    head_w = 85.0
    torso_h = 175.0
    leg_h = 215.0
    pelvis_y = -leg_h
    shoulder_y = pelvis_y - torso_h + 18.0
    neck_base_y = pelvis_y - torso_h

    # --- LEGS (Symmetric left/right bones, borderless knee caps) ---
    for side_sign in (-1, 1):
        hip = (side_sign * 22.0, pelvis_y)
        knee = (side_sign * 24.0, pelvis_y + 105.0)
        ankle = (side_sign * 24.0, -14.0)
        leg_col = spec['saree_body'] if spec['saree'] else spec['pants']
        draw_borderless_limb(c, hip, knee, ankle, 30.0, 25.0, 21.0, leg_col, leg_col, 3.0)
        # Foot
        c.new_sub_path()
        c.move_to(ankle[0] - 11, ankle[1])
        c.line_to(ankle[0] + 13, ankle[1])
        c.line_to(ankle[0] + 15, 0)
        c.line_to(ankle[0] - 13, 0)
        c.close_path()
        c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
        c.set_line_width(5.0)
        c.stroke_preserve()
        c.set_source_rgba(*hex_rgb('#2A1E17', 1.0))
        c.fill()

    # --- FAR ARM (Z: 50) ---
    sh_l = (-46.0, shoulder_y)
    el_l = (sh_l[0] - 84.0 * math.sin(math.radians(arm_l[0])),
            sh_l[1] + 84.0 * math.cos(math.radians(arm_l[0])))
    wr_l = (el_l[0] - 78.0 * math.sin(math.radians(arm_l[0] + arm_l[1])),
            el_l[1] + 78.0 * math.cos(math.radians(arm_l[0] + arm_l[1])))
    draw_borderless_limb(c, sh_l, el_l, wr_l, 22.0, 19.0, 16.0, spec['shirt'], spec['skin'], 3.0)
    draw_articulated_hand(c, wr_l, math.radians(arm_l[0] + arm_l[1]), 0.95, spec['skin'], hand_l, 'L', view)

    # --- TORSO (Breathing scaleY) ---
    c.save()
    c.translate(0, pelvis_y)
    c.scale(1.0, breath)
    c.translate(0, -pelvis_y)

    def torso_path():
        c.new_sub_path()
        c.move_to(-48, shoulder_y - 12)
        c.curve_to(-30, shoulder_y - 22, 30, shoulder_y - 22, 48, shoulder_y - 12)
        c.line_to(42, pelvis_y + 18)
        c.line_to(-42, pelvis_y + 18)
        c.close_path()

    torso_path()
    c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
    c.set_line_width(6.0)
    c.stroke_preserve()
    c.set_source_rgba(*hex_rgb(spec['saree_body'] if spec['saree'] else spec['shirt'], 1.0))
    c.fill()

    # Outfit details (Front vs Back)
    if spec['saree']:
        # Maroon + gold border pallu diagonal
        c.save()
        torso_path()
        c.clip()
        c.new_sub_path()
        c.move_to(-52, shoulder_y - 18)
        c.line_to(48, pelvis_y + 20)
        c.line_to(56, pelvis_y + 20)
        c.line_to(-38, shoulder_y - 24)
        c.close_path()
        c.set_source_rgba(*hex_rgb(spec['saree_border'], 1.0))
        c.fill()
        c.new_sub_path()
        c.move_to(-46, shoulder_y - 20)
        c.line_to(52, pelvis_y + 20)
        c.set_source_rgba(*hex_rgb(spec['saree_gold'], 1.0))
        c.set_line_width(2.5)
        c.stroke()
        c.restore()
    else:
        if view == 'front':
            # Twin chest stripes (matches Nikhil 00:00 / 00:19)
            c.save()
            torso_path()
            c.clip()
            c.set_source_rgba(*hex_rgb(spec['stripe'], 0.9))
            c.rectangle(-50, shoulder_y + 42, 100, 4.0)
            c.fill()
            c.rectangle(-50, shoulder_y + 51, 100, 2.0)
            c.fill()
            c.restore()
        else:
            # Back view shoulder blade seam
            c.set_source_rgba(*hex_rgb(INNER_COL, 0.35))
            c.set_line_width(1.5)
            c.move_to(-36, shoulder_y + 18)
            c.curve_to(-12, shoulder_y + 24, 12, shoulder_y + 24, 36, shoulder_y + 18)
            c.stroke()

    c.restore()  # end torso breathing

    # --- NECK & HEAD (Z: 80–85) ---
    c.save()
    c.translate(0, head_bob)

    # Neck (continuous behind chin, no black neck-cut line)
    c.new_sub_path()
    c.move_to(-16, neck_base_y + 8)
    c.line_to(-15, neck_base_y - 36)
    c.line_to(15, neck_base_y - 36)
    c.line_to(16, neck_base_y + 8)
    c.close_path()
    c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
    c.set_line_width(5.5)
    c.stroke_preserve()
    c.set_source_rgba(*hex_rgb(spec['skin'], 1.0))
    c.fill()

    # Soft under-chin cast shadow (#6E452B at 35%)
    c.set_source_rgba(*hex_rgb('#6E452B', 0.38))
    c.arc(0, neck_base_y - 28, 16, 0, math.pi)
    c.fill()

    head_cy = neck_base_y - 26 - head_h * 0.5

    # Head base oval tapering to soft U-chin
    def head_path():
        c.new_sub_path()
        c.move_to(-head_w * 0.5, head_cy - 10)
        c.curve_to(-head_w * 0.5, head_cy - head_h * 0.55, head_w * 0.5, head_cy - head_h * 0.55, head_w * 0.5, head_cy - 10)
        c.curve_to(head_w * 0.48, head_cy + head_h * 0.32, head_w * 0.22, head_cy + head_h * 0.52, 0, head_cy + head_h * 0.52)
        c.curve_to(-head_w * 0.22, head_cy + head_h * 0.52, -head_w * 0.48, head_cy + head_h * 0.32, -head_w * 0.5, head_cy - 10)
        c.close_path()

    # Ears (spanning 44%–64% head height)
    for es in (-1, 1):
        c.new_sub_path()
        c.arc(es * (head_w * 0.5 + 3), head_cy + 4, 8, 0, 2 * math.pi)
        c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
        c.set_line_width(4.8)
        c.stroke_preserve()
        c.set_source_rgba(*hex_rgb(spec['skin'], 1.0))
        c.fill()

    head_path()
    c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
    c.set_line_width(6.0)
    c.stroke_preserve()
    c.set_source_rgba(*hex_rgb(spec['skin'], 1.0))
    c.fill()

    if view == 'back':
        # BACK VIEW: Full back hair or saree pallu hood covering 100% of skull
        if spec['saree']:
            c.new_sub_path()
            c.arc(0, head_cy - 4, head_w * 0.58, math.pi * 0.85, math.pi * 2.15)
            c.line_to(head_w * 0.56, neck_base_y + 18)
            c.line_to(-head_w * 0.56, neck_base_y + 18)
            c.close_path()
            c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            c.set_line_width(6.0)
            c.stroke_preserve()
            c.set_source_rgba(*hex_rgb(spec['saree_body'], 1.0))
            c.fill()
        else:
            c.new_sub_path()
            c.arc(0, head_cy - 6, head_w * 0.53, math.pi * 0.82, math.pi * 2.18)
            c.line_to(head_w * 0.44, head_cy + 26)
            c.line_to(-head_w * 0.44, head_cy + 26)
            c.close_path()
            c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            c.set_line_width(6.0)
            c.stroke_preserve()
            c.set_source_rgba(*hex_rgb(spec['hair'], 1.0))
            c.fill()
    else:
        # FRONT VIEW: Face features, blinks, fear pupils, glasses/bindi
        # Blink cycle: 5 frames every 3.6s
        blink_phase = (t % 3.6)
        is_closed = (0.06 <= blink_phase <= 0.13)
        is_half = (0.03 <= blink_phase < 0.06) or (0.13 < blink_phase <= 0.16)

        eye_y = head_cy - 2.0
        eye_dx = 17.5
        pupil_scale = 0.24 if expr in ('fear', 'shock', 'dread') else 0.38
        brow_tilt = 0.24 if expr in ('fear', 'worried', 'dread') else (-0.22 if expr == 'angry' else 0.0)

        for side_s in (-1, 1):
            ex = side_s * eye_dx
            # Eyebrow
            c.save()
            c.translate(ex, eye_y - 13)
            c.rotate(-side_s * brow_tilt)
            c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            c.set_line_width(2.4)
            c.move_to(-9, 0)
            c.curve_to(-3, -2.5, 3, -2.5, 9, 0)
            c.stroke()
            c.restore()

            # Eyes
            if is_closed:
                c.set_source_rgba(*hex_rgb(INNER_COL, 1.0))
                c.set_line_width(2.0)
                c.move_to(ex - 8, eye_y)
                c.curve_to(ex - 3, eye_y + 3, ex + 3, eye_y + 3, ex + 8, eye_y)
                c.stroke()
            else:
                eye_h = 3.5 if is_half else 6.8
                c.save()
                c.translate(ex, eye_y)
                c.scale(1.0, eye_h / 8.5)
                c.arc(0, 0, 8.5, 0, 2 * math.pi)
                c.set_source_rgba(*hex_rgb('#D2C9C6' if 'night' in mood else '#E8E3DC', 1.0))
                c.fill_preserve()
                c.set_source_rgba(*hex_rgb(INNER_COL, 1.0))
                c.set_line_width(1.6)
                c.stroke()
                # Pupil
                c.arc(0, 0, 8.5 * pupil_scale * 1.9, 0, 2 * math.pi)
                c.set_source_rgba(*hex_rgb('#121010', 1.0))
                c.fill()
                # Specular catchlight dot
                c.arc(-1.5, -1.5, 1.3, 0, 2 * math.pi)
                c.set_source_rgba(1, 1, 1, 0.75)
                c.fill()
                c.restore()

            # Under-eye fear/age lines
            if expr in ('fear', 'worried', 'dread') or spec['elder']:
                c.set_source_rgba(*hex_rgb('#2B1B17', 0.30))
                c.set_line_width(1.2)
                c.arc(ex, eye_y + 3, 8.5, 0.25 * math.pi, 0.75 * math.pi)
                c.stroke()

        # Subtle nose-bridge line (no thick dark nose triangle!)
        c.set_source_rgba(*hex_rgb(INNER_COL, 0.75))
        c.set_line_width(1.4)
        c.move_to(0, eye_y + 2)
        c.line_to(-2, eye_y + 16)
        c.line_to(2.5, eye_y + 18)
        c.stroke()

        # Mouth Visemes
        my = head_cy + 29.0
        c.set_source_rgba(*hex_rgb(INNER_COL, 1.0))
        c.set_line_width(1.8)
        if viseme == 'closed':
            c.move_to(-10, my)
            c.curve_to(-3, my + (2.5 if expr == 'happy' else -1.5), 3, my + (2.5 if expr == 'happy' else -1.5), 10, my)
            c.stroke()
        elif viseme == 'O':
            c.arc(0, my + 2, 5.5, 0, 2 * math.pi)
            c.set_source_rgba(*hex_rgb('#3B1518', 1.0))
            c.fill_preserve()
            c.set_source_rgba(*hex_rgb(INNER_COL, 1.0))
            c.stroke()
        elif viseme == 'scared':
            c.rectangle(-11, my - 3, 22, 7.5)
            c.set_source_rgba(*hex_rgb('#DDD6CE', 1.0))
            c.fill_preserve()
            c.set_source_rgba(*hex_rgb(INNER_COL, 1.0))
            c.stroke()
            c.move_to(-11, my + 0.8)
            c.line_to(11, my + 0.8)
            c.stroke()
        else:  # 'A' / 'E' / 'slight'
            oh = 4.5 if viseme == 'slight' else 8.5
            c.new_sub_path()
            c.move_to(-11, my - 2)
            c.line_to(11, my - 2)
            c.curve_to(9, my + oh, -9, my + oh, -11, my - 2)
            c.close_path()
            c.set_source_rgba(*hex_rgb('#3B1518', 1.0))
            c.fill_preserve()
            c.set_source_rgba(*hex_rgb(INNER_COL, 1.0))
            c.stroke()

        # Dadi bindi & round wire glasses
        if spec.get('bindi'):
            c.arc(0, eye_y - 14, 4.2, 0, 2 * math.pi)
            c.set_source_rgba(*hex_rgb(spec['bindi'], 1.0))
            c.fill()
        if spec['elder']:
            c.set_source_rgba(*hex_rgb('#4A3828', 1.0))
            c.set_line_width(1.6)
            for gx in (-eye_dx, eye_dx):
                c.arc(gx, eye_y, 12.5, 0, 2 * math.pi)
                c.stroke()
            c.move_to(-5, eye_y)
            c.line_to(5, eye_y)
            c.stroke()

        # Hair / Saree Pallu Hood
        if spec['saree']:
            c.new_sub_path()
            c.arc(0, head_cy - 6, head_w * 0.59, math.pi * 0.92, math.pi * 2.08)
            c.line_to(head_w * 0.54, neck_base_y + 14)
            c.line_to(head_w * 0.44, neck_base_y + 14)
            c.line_to(head_w * 0.45, head_cy - 8)
            c.arc_negative(0, head_cy - 8, head_w * 0.45, 0, math.pi)
            c.line_to(-head_w * 0.44, neck_base_y + 14)
            c.line_to(-head_w * 0.54, neck_base_y + 14)
            c.close_path()
            c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            c.set_line_width(5.5)
            c.stroke_preserve()
            c.set_source_rgba(*hex_rgb(spec['saree_body'], 1.0))
            c.fill()
        else:
            # Nikhil swept bangs (matches 00:19)
            c.new_sub_path()
            c.arc(0, head_cy - 10, head_w * 0.53, math.pi * 0.95, math.pi * 2.05)
            c.line_to(head_w * 0.48, head_cy - 12)
            c.line_to(24, head_cy - 24)
            c.line_to(12, head_cy - 14)
            c.line_to(0, head_cy - 25)
            c.line_to(-14, head_cy - 13)
            c.line_to(-26, head_cy - 23)
            c.line_to(-head_w * 0.48, head_cy - 12)
            c.close_path()
            c.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
            c.set_line_width(5.5)
            c.stroke_preserve()
            c.set_source_rgba(*hex_rgb(spec['hair'], 1.0))
            c.fill()

    c.restore()  # end head

    # --- NEAR ARM (Z: 90 — completely borderless elbow/wrist) ---
    sh_r = (46.0, shoulder_y)
    el_r = (sh_r[0] + 84.0 * math.sin(math.radians(arm_r[0])),
            sh_r[1] + 84.0 * math.cos(math.radians(arm_r[0])))
    wr_r = (el_r[0] + 78.0 * math.sin(math.radians(arm_r[0] + arm_r[1])),
            el_r[1] + 78.0 * math.cos(math.radians(arm_r[0] + arm_r[1])))
    draw_borderless_limb(c, sh_r, el_r, wr_r, 22.0, 19.0, 16.0, spec['shirt'], spec['skin'], 3.0)
    draw_articulated_hand(c, wr_r, math.radians(-(arm_r[0] + arm_r[1])), 0.95, spec['skin'], hand_r, 'R', view)

    c.restore()  # end character transform

    # --- ANTI-STICKER AMBIENT TINT & RIM LIGHT (Z: 95) ---
    pil_char = surface_to_pil(char_surf)
    if m['char_tint'] and m['char_tint_a'] > 0.0:
        arr = np.array(pil_char, dtype=np.float32)
        tr, tg, tb, _ = hex_rgb(m['char_tint'])
        ta = m['char_tint_a']
        # Multiply blend on RGB while preserving alpha
        arr[:, :, 0] = arr[:, :, 0] * (1.0 - ta + ta * tr)
        arr[:, :, 1] = arr[:, :, 1] * (1.0 - ta + ta * tg)
        arr[:, :, 2] = arr[:, :, 2] * (1.0 - ta + ta * tb)
        pil_char = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), mode='RGBA')

    final_char_surf = pil_to_surface(pil_char)
    ctx.save()
    ctx.set_source_surface(final_char_surf, 0, 0)
    ctx.paint()
    ctx.restore()

# ==============================================================================
# 5. SETS, PROPS & DEVANAGARI TITLE CARD
# ==============================================================================
def draw_courtyard_bg(ctx, mood='day_courtyard'):
    m = MOODS[mood]
    # Sky & Ochre Plaster Wall
    ctx.set_source_rgba(*hex_rgb(m['floor'], 1.0))
    ctx.rectangle(0, 0, W, H)
    ctx.fill()

    ctx.set_source_rgba(*hex_rgb(m['wall'], 1.0))
    ctx.rectangle(0, 180, W, 560)
    ctx.fill()

    # Mottled brick patches & 1.2px wall cracks (Anti-Plastic Rule)
    ctx.set_source_rgba(*hex_rgb('#7A462B', 0.45))
    ctx.arc(380, 310, 46, 0, 2 * math.pi); ctx.fill()
    ctx.arc(1460, 270, 52, 0, 2 * math.pi); ctx.fill()

    ctx.set_source_rgba(*hex_rgb('#2A1F18', 0.65))
    ctx.set_line_width(1.5)
    ctx.move_to(520, 220); ctx.line_to(545, 290); ctx.line_to(530, 355); ctx.stroke()
    ctx.move_to(1220, 200); ctx.line_to(1195, 275); ctx.line_to(1210, 330); ctx.stroke()

    # Veranda arches on left + arched wooden door on right + handpump
    ctx.set_source_rgba(*hex_rgb('#3E342B', 1.0))
    for ax in (160, 340, 520):
        ctx.new_sub_path()
        ctx.arc(ax, 460, 62, math.pi, 2 * math.pi)
        ctx.line_to(ax + 62, 740)
        ctx.line_to(ax - 62, 740)
        ctx.close_path()
        ctx.fill()

    # Paneled wooden door on right
    ctx.set_source_rgba(*hex_rgb('#4A3222', 1.0))
    ctx.arc(1350, 470, 85, math.pi, 2 * math.pi)
    ctx.line_to(1435, 740)
    ctx.line_to(1265, 740)
    ctx.close_path()
    ctx.fill_preserve()
    ctx.set_source_rgba(*hex_rgb(OUTLINE_COL, 1.0))
    ctx.set_line_width(3.0)
    ctx.stroke()

    # Handpump silhouette
    ctx.set_source_rgba(*hex_rgb('#232931', 1.0))
    ctx.rectangle(1660, 560, 26, 180); ctx.fill()
    ctx.move_to(1673, 580); ctx.line_to(1765, 530); ctx.set_line_width(10); ctx.stroke()

    # Wall-to-floor ambient occlusion gradient
    ao = cairo.LinearGradient(0, 700, 0, 745)
    ao.add_color_stop_rgba(0, 0, 0, 0, 0.0)
    ao.add_color_stop_rgba(1, 0, 0, 0, 0.35)
    ctx.set_source(ao)
    ctx.rectangle(0, 700, W, 45)
    ctx.fill()

def draw_door_pov(ctx, crack_open=0.0):
    """Matches 00:13.25 - 00:15.5 POV Double Door Light-Crack Reveal."""
    ctx.set_source_rgba(*hex_rgb('#090F1C', 1.0))
    ctx.rectangle(0, 0, W, H)
    ctx.fill()

    # Floor light spill cone
    cone = cairo.LinearGradient(W * 0.5, 810, W * 0.5, H)
    cone.add_color_stop_rgba(0, 0.78, 0.84, 0.94, 0.55)
    cone.add_color_stop_rgba(1, 0.23, 0.27, 0.37, 0.15)
    ctx.set_source(cone)
    ctx.move_to(710, 810); ctx.line_to(1210, 810); ctx.line_to(1380, H); ctx.line_to(540, H)
    ctx.close_path(); ctx.fill()

    # Double paneled wooden door
    ctx.set_source_rgba(*hex_rgb('#0D182E', 1.0))
    ctx.rectangle(700, 120, 520, 690)
    ctx.fill_preserve()
    ctx.set_source_rgba(*hex_rgb('#05080F', 1.0))
    ctx.set_line_width(12.0)
    ctx.stroke()

    # Recessed panels
    ctx.set_source_rgba(*hex_rgb('#081020', 0.85))
    for px in (735, 985):
        ctx.rectangle(px, 165, 200, 260); ctx.fill()
        ctx.rectangle(px, 465, 200, 290); ctx.fill()

    # Bottom threshold glow
    ctx.set_source_rgba(*hex_rgb('#DCE4F2', 0.90))
    ctx.rectangle(705, 804, 510, 8); ctx.fill()

    # Center vertical crack light (opens at 00:14.75)
    if crack_open > 0.01:
        cw = 8.0 * crack_open
        ctx.set_source_rgba(*hex_rgb('#EEF4FF', 0.95))
        ctx.rectangle(W * 0.5 - cw * 0.5, 126, cw, 680)
        ctx.fill()

def draw_title_card(ctx, main_text="रात को झाड़ू मत लगाना", sub_text="भाग 1", alpha=1.0):
    """Renders crisp Hindi Devanagari title card via Pillow (zero broken matras)."""
    img = Image.new('RGBA', (W, H), (0, 0, 0, 255))
    draw = ImageDraw.Draw(img)
    font_paths = [
        "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf",
        "/system/fonts/NotoSansDevanagari-VF.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    ]
    f_main = f_sub = ImageFont.load_default()
    for fp in font_paths:
        if os.path.exists(fp):
            f_main = ImageFont.truetype(fp, 72)
            f_sub = ImageFont.truetype(fp, 30)
            break

    # Center text
    b1 = draw.textbbox((0, 0), main_text, font=f_main)
    w1, h1 = b1[2] - b1[0], b1[3] - b1[1]
    draw.text(((W - w1) / 2, H * 0.44), main_text, font=f_main, fill=(237, 221, 213, int(255 * alpha)))

    b2 = draw.textbbox((0, 0), sub_text, font=f_sub)
    w2 = b2[2] - b2[0]
    draw.text(((W - w2) / 2, H * 0.54), sub_text, font=f_sub, fill=(152, 65, 73, int(255 * alpha)))

    surf = pil_to_surface(img)
    ctx.set_source_surface(surf, 0, 0)
    ctx.paint()

# ==============================================================================
# 6. REFERENCE SEQUENCE RENDERER (6 SHOTS MATCHING 1000001259.mp4)
# ==============================================================================
def render_frame(t):
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, W, H)
    ctx = cairo.Context(surf)

    if t < 3.5:
        # SHOT 1 (0.0-3.5s): Night Indoor Bedroom MCU (Dadi & Nikhil, 15px DoF BG blur)
        lt = t / 3.5
        zoom = lerp(1.00, 1.05, ease_out_cubic(lt))
        ctx.save()
        ctx.translate(W * 0.5, H * 0.45)
        ctx.scale(zoom, zoom)
        ctx.translate(-W * 0.5, -H * 0.45)

        def night_room(c):
            c.set_source_rgba(*hex_rgb('#0E1624', 1.0)); c.rectangle(0, 0, W, H); c.fill()
            c.set_source_rgba(*hex_rgb('#5A7099', 0.28))
            c.move_to(220, 140); c.line_to(520, 140); c.line_to(880, 900); c.line_to(380, 900); c.close_path(); c.fill()

        draw_blurred_layer(ctx, night_room, blur_px=15.0)
        draw_character(ctx, 'dadi', 760, 1340, t, scale=1.55, view='front', expr='fear',
                       viseme='O' if int(t * 10) % 3 == 0 else 'closed',
                       arm_l=(28, 115), arm_r=(-28, -115), hand_l='relaxed', hand_r='relaxed', mood='night_indoor')
        draw_character(ctx, 'nikhil', 1220, 1340, t, scale=1.55, view='front', expr='fear',
                       viseme='scared', arm_l=(20, 95), arm_r=(-35, -105),
                       hand_l='grip', hand_r='grip', mood='night_indoor')
        apply_radial_vignette(ctx, 0.68)
        ctx.restore()

    elif t < 6.0:
        # SHOT 2 (3.5-6.0s): POV Double Door Light-Crack Reveal (matches 00:13.25-00:15.5)
        lt = (t - 3.5) / 2.5
        zoom = lerp(1.00, 1.04, lt)
        crack = clamp((lt - 0.55) / 0.25, 0.0, 1.0)
        ctx.save()
        ctx.translate(W * 0.5, H * 0.5); ctx.scale(zoom, zoom); ctx.translate(-W * 0.5, -H * 0.5)
        draw_door_pov(ctx, crack_open=crack)
        apply_radial_vignette(ctx, 0.65)
        ctx.restore()

    elif t < 8.5:
        # SHOT 3 (6.0-8.5s): Pure Black Hindi Title Card ("रात को झाड़ू मत लगाना / भाग 1")
        lt = (t - 6.0) / 2.5
        alpha = clamp(lt / 0.20, 0.0, 1.0) * clamp((1.0 - lt) / 0.20, 0.0, 1.0)
        draw_title_card(ctx, "रात को झाड़ू मत लगाना", "भाग 1", alpha=alpha)

    elif t < 12.0:
        # SHOT 4 (8.5-12.0s): Day Courtyard MCU on Nikhil (15px DoF blur, zero elbow cut lines)
        lt = (t - 8.5) / 3.5
        zoom = lerp(1.00, 1.05, ease_out_cubic(lt))
        ctx.save()
        ctx.translate(W * 0.5, H * 0.42); ctx.scale(zoom, zoom); ctx.translate(-W * 0.5, -H * 0.42)
        draw_blurred_layer(ctx, lambda c: draw_courtyard_bg(c, 'day_courtyard'), blur_px=15.0)
        vis = ['A', 'slight', 'O', 'closed'][int(t * 11) % 4]
        draw_character(ctx, 'nikhil', 960, 1340, t, scale=1.58, view='front', expr='worried',
                       viseme=vis, arm_l=(12, 16), arm_r=(-34, -85),
                       hand_l='relaxed', hand_r='open_shock', mood='day_courtyard')
        apply_radial_vignette(ctx, 0.15)
        ctx.restore()

    elif t < 15.5:
        # SHOT 5 (12.0-15.5s): Day Courtyard MCU on Dadi Pointing Index Finger (matches 00:25-00:27)
        lt = (t - 12.0) / 3.5
        zoom = lerp(1.00, 1.04, ease_out_cubic(lt))
        raise_p = ease_in_out_sine(clamp(lt / 0.28, 0.0, 1.0))
        arm_r_pose = (lerp(-14, -46, raise_p), lerp(-18, -118, raise_p))
        ctx.save()
        ctx.translate(W * 0.5, H * 0.42); ctx.scale(zoom, zoom); ctx.translate(-W * 0.5, -H * 0.42)
        draw_blurred_layer(ctx, lambda c: draw_courtyard_bg(c, 'day_courtyard'), blur_px=15.0)
        vis = ['slight', 'A', 'closed', 'O'][int(t * 10) % 4]
        draw_character(ctx, 'dadi', 920, 1340, t, scale=1.58, view='front', expr='worried',
                       viseme=vis, arm_l=(14, 18), arm_r=arm_r_pose,
                       hand_l='relaxed', hand_r='point' if raise_p > 0.5 else 'relaxed', mood='day_courtyard')
        apply_radial_vignette(ctx, 0.15)
        ctx.restore()

    else:
        # SHOT 6 (15.5-18.0s): Dusk Courtyard + Blurred Foreground Broom Sweep (matches 00:28)
        lt = (t - 15.5) / 2.5
        draw_courtyard_bg(ctx, 'evening_dusk')
        broom_x = lerp(-250, 480, ease_in_out_sine(lt))

        def fg_broom(c):
            c.save()
            c.translate(broom_x, 860)
            c.rotate(-0.06)
            # Red-laced handle
            c.set_source_rgba(*hex_rgb('#C9A46A', 1.0))
            c.rectangle(-420, -28, 520, 56); c.fill()
            c.set_source_rgba(*hex_rgb('#B52B2B', 1.0))
            c.set_line_width(6.0)
            for bx in range(-380, 70, 38):
                c.move_to(bx, -26); c.line_to(bx + 28, 26); c.stroke()
                c.move_to(bx + 28, -26); c.line_to(bx, 26); c.stroke()
            # Bristles
            c.set_source_rgba(*hex_rgb('#B5944B', 1.0))
            c.move_to(100, -32); c.line_to(860, -75); c.line_to(890, 95); c.line_to(100, 32); c.close_path(); c.fill()
            c.restore()

        draw_blurred_layer(ctx, fg_broom, blur_px=8.0)
        apply_radial_vignette(ctx, 0.48)

    return surf

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--mode', choices=['qc', 'full'], default='qc')
    parser.add_argument('--out', default='reference_style_out.mp4')
    args = parser.parse_args()

    if args.mode == 'qc':
        # Render 2x2 QC Contact Sheet (4 key shots in ~4 seconds)
        timestamps = [1.2, 5.2, 10.2, 14.0]
        thumbs = []
        for ts in timestamps:
            pil = surface_to_pil(render_frame(ts)).resize((960, 540), Image.LANCZOS)
            thumbs.append(pil)
        sheet = Image.new('RGB', (1920, 1080))
        sheet.paste(thumbs[0], (0, 0))
        sheet.paste(thumbs[1], (960, 0))
        sheet.paste(thumbs[2], (0, 540))
        sheet.paste(thumbs[3], (960, 540))
        sheet.save('qc_sheet.png')
        print("Saved qc_sheet.png (1920x1080 2x2 contact sheet)")
    else:
        dur = 18.0
        total_frames = int(dur * FPS)
        cmd = [
            'ffmpeg', '-y', '-f', 'rawvideo', '-vcodec', 'rawvideo',
            '-s', f'{W}x{H}', '-pix_fmt', 'bgra', '-r', str(FPS),
            '-i', '-', '-c:v', 'libx264', '-crf', '18', '-preset', 'veryfast',
            '-pix_fmt', 'yuv420p', args.out
        ]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        for f in range(total_frames):
            surf = render_frame(f / FPS)
            proc.stdin.write(surf.get_data())
        proc.stdin.close()
        proc.wait()
        print(f"Rendered full 1080p MP4 -> {args.out}")

if __name__ == '__main__':
    main()