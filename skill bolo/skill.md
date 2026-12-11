---
name: "folklore-horror-25d-cutout"
description: "Production 2.5D layered vector-cutout animation skill (Python + pycairo + Pillow + ffmpeg) reverse-engineered to 1:1 fidelity from Indian folklore horror reference videos. Enforces 2-pass borderless limb joints, articulated 5-pose hands, dual front/back character views, 1080p DoF blur, anti-sticker night tinting, dynamic <=4.5s camera cuts, and Devanagari title/subtitle shaping."
---

# 2.5D Indian Folklore Horror Cutout Animation (`SKILL.md`)

## 1. Master Pipeline & Output Lock
- **Engine:** Python (`pycairo` + `Pillow` with `libraqm` + `numpy` + `ffmpeg`) rendering `1920x1080` (`16:9`) at constant `30 fps` (`33.33 ms/frame`), H.264 `CRF 18`, `yuv420p` (or `1080x1920` for `9:16` Shorts).
- **Animation Timing:** Continuous `30 fps` (`easeInOutSine` / `easeInOutCubic`) for all limb rotations and camera moves; stepped `2–4 frame` (`66–133 ms`) hard-cut swaps for mouth visemes and eye blinks.
- **Strict Visual Bans (NEVER DO THIS):**
  - NEVER draw dark horizontal black cut lines across shoulders, elbows, wrists, hips, knees, or ankles.
  - NEVER draw round mitten blobs for hands; always render articulated fingers + thumb.
  - NEVER use neon colours (`S > 65%`, no `#4cc9f0` cyan or `#FF0000` red rims) or un-tinted `#FFFFFF` whites in night/dusk scenes (cap night luminance at `#D2C9C6` / `82%`).
  - NEVER render sharp unblurred light polygons; all window rays and lamp glows must pass through Gaussian blur + `Screen` blend.
  - NEVER pass Hindi Devanagari strings directly to Cairo's `show_text()`; always render Devanagari via Pillow (`NotoSansDevanagari-Bold`).

---

## 2. Reference Colour Palette & Lighting Table (1080p)

| Scene Mood | Ambient Wall / Floor | Key Light | Rim Light (1080p) | Practical Glow / Beam | Shadow (Multiply) | Radial Vignette |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Day (Courtyard)** | `#D8C7A6` / `#B5C2CC` | `#FFF3D6`, Top-Left `35°`, `85%` | `#F2E4C6`, `1.5 px` | None (`0%`) | `22%`, `#4A3820` | `15%`, feather `45%` |
| **Evening / Dusk** | `#3C2D25` / `#302F3B` | `#D99B58`, Top-Left `45°`, `65%` | `#E6A96C`, `2.0 px` | Lantern `#FFAE42`/`#F6F1D7`, `42 px` blur, `Screen`, `48%` | `35%`, `#1C120E` | `48%`, feather `38%` |
| **Indoor Warm Bulb** | `#4E4D52` / `#2B170E` | `#F6F1D7`, Top-Right `60°`, `78%` | `#EBCB99`, `2.5 px` | Bulb `#F6F1D7`/`#E8A84B`, `65 px` blur, `Add/Screen`, `62%` | `45%`, `#140B07` | `55%`, feather `35%` |
| **Night Indoor** | `#0E1624` / `#060A12` | `#2F3C59`, Top-Left `32°`, `42%` | Moon `#5B7399` (`2.0 px`) + Diya `#D9822B` (`1.5 px`) | Window `#5A7099` (`36 px`, `Screen`, `28%`); Diya `#FF9D33` (`48 px`, `Screen`, `35%`) | `55%`, `#04070E` | `68%`, feather `30%` |
| **Night Exterior** | `#090E1A` / `#151E33` | `#262F4B`, Top-Down `15°`, `35%` | `#4E628A`, `1.5 px` | None (or torch `#D6D4CC`, `18 px` blur, `Screen`, `40%`) | `68%`, `#010305` | `72%`, feather `28%` |

---

## 3. Character Proportions, 2-Pass Borderless Rigging & Dual Views
- **Proportions:** Adult/Teen head-to-body `1:4.8` (Child `1:4.0`), neck `32%–38%` of head height, eye width `19%` of head (`Y: 48%`), brows `39%`, nose `63%`, mouth `76%`, ears `44%–64%`.
- **Linework & Shading (1080p):**
  - Outer silhouette stroke: `#14100E`, uniform `3.0 px` (`round` caps/joins).
  - Inner detail stroke (collar, folds, facial lines, finger dividers): `#1E1714`, uniform `1.5 px`.
  - Shading: Flat earthy fill (`S = 22%–48%`) + 1-step soft gradient shadow (`Multiply 24%`, `#3B2314`) + under-chin cast shadow (`#6E452B` at `35%`).
- **2-Pass Borderless Joint Rule (MANDATORY):**
  - **Pass 1 (Outer Silhouette):** Stroke the combined limb chain (`shoulder -> elbow -> wrist` or `hip -> knee -> ankle`) with `3.0 px` `#14100E`.
  - **Pass 2 (Borderless Fill + Joint Cap):** Fill upper segment, lower segment, and a circular joint cap (`radius = limb_width * 0.5`, `stroke = None`) at the pivot with matching colour so joints bend seamlessly with zero internal black cut lines.
- **Left/Right Symmetry & Angle Clamps:**
  - Use identical bone constants for left and right limbs (`0.94x` foreshortening max on far side in `3/4` view).
  - Clamp `Elbow` to `0°..+130°` (inward bend only), `Knee` to `0°..-135°` (backward bend only), `Neck` to `±14°`, `Torso` to `-8°..+26°`.
- **Dual-View Architecture (`view='front'` vs `view='back'`):**
  - `view='front'`: Full face, collar/buttons/pallu, thumbs pointing inward toward body centerline.
  - `view='back'`: Hide all facial features; render full back hair/bun/pallu over head (`Z: 80`), back collar curve + `1.2 px` shoulder-blade seam, and flip thumb polarity.
- **Articulated 5-Pose Hands (`hand_pose`):**
  - `'relaxed'`, `'point'` (extended index finger + 3 curled fingers + tucked thumb), `'grip'` (4 wrapped fingers + thumb over prop shaft), `'open_shock'` (5 splayed fingers), `'fist'`.
- **Anti-Sticker Lighting Blend (Alpha-Masked Over Character Group):**
  - *Evening:* Multiply `#3C2218` (`32%`) + Left Rim `#E6A96C` (`2.0 px`).
  - *Night Indoor:* Multiply `#0D1930` (`56%`) + Left Moon Rim `#5B7399` (`2.0 px`) + optional Diya Rim `#D9822B` (`1.5 px`).
  - *Night Exterior:* Multiply `#081024` (`65%`) + Top-Left Rim `#4E628A` (`1.5 px`).

---

## 4. Expressions, Lip-Sync & Micro-Motion
- **Fear / Shock Lock:** Shrink pupil from `38%` to `24%` of eye width (exposing sclera all around) + `+14°` inner-brow lift + `#2B1B17` under-eye shadow (`25%`). Never put happy smiles on characters during horror/mistake dialogue.
- **Blink & Idle:** Blink every `3.2–4.8 s` (`5 frames`: `1f` half -> `2f` closed -> `1f` half). Idle breathing `torso scaleY 1.000 -> 1.012` over `3.2 s` + head bob `±2.5 px` Y (`+0.3 s` offset).
- **Lip-Sync:** Hard-cut 6-viseme swaps (`closed`, `slight`, `A`, `O`, `E`, `scared`) every `2–4 frames` (`66–133 ms`), returning to `closed` on pauses `>= 150 ms`.

---

## 5. Z-Index Stack, DoF Blur, Camera Pacing & Audio Sync
- **Z-Index Order (Back -> Front):**
  `10` BG Wall/Sky -> `20` BG Props -> `30` MG Floor -> `40` Ground Contact Shadow (`#0B0908`, `10 px` blur, `scaleY: 0.22`, opacity `45%` day / `65%` night) -> `50` Far Arm -> `60` Legs -> `70` Torso -> `80` Head -> `85` Face (hidden in `view='back'`) -> `90` Near Arm/Hand -> `95` Anti-Sticker Tint & Rim -> `100` FG Prop/Silhouette -> `110` Gaussian Light Beams/Particles -> `120` Radial Vignette & `3%` Film Grain -> `130` Devanagari Typography/UI.
- **DoF Blur (1080p):** Wide shots BG `0–2 px`; Medium/Close-ups BG `14–18 px` Gaussian blur, MG `8–10 px`, Character `0 px`, FG props `4–6 px`.
- **Camera & Cuts:**
  - **Hard Max Shot Duration:** `4.5 s` (`135 frames`). Every shot MUST have active zoom (`1.00 -> 1.05`) or pan (`35–55 px/s`) — zero static holds.
  - Framing heights: Wide `52%–62%`, Medium `55%–68%`, Close-up `78%–88%`. Scare shake `±6 px` at `15 Hz` for `0.4–0.8 s`.
  - Never repeat the same angle/position across consecutive cuts; insert dedicated ECU prop/action shots (`broom grip`, `door light crack`, `clock`, `diya`) for every scripted physical action.
- **Audio & Title Cards:**
  - Pure `#000000` title card: Bold Devanagari `#EDDDD5` main title + `#984149` part subtitle (`450 ms` fade + scale `0.97 -> 1.00`).
  - Leave `0.4–0.7 s` total BGM silence before horror stingers/reveals and `0.5 s` VO pause during key Foley SFX (broom sweep, door creak).