# The animated About box

`ShowAboutBox` (`mac/src/main.c`) plays a 192×192, 250-frame animation of the
bridge with traffic (≈31 s per loop, 60 Hz tick timing) next to the About text.
Monochrome screens fall back to `ShowAboutBoxMono`, and a missing or malformed
resource set falls back to `ShowAboutBoxLegacy` (the static logo).

The resources are generated and pasted into `mac/AppleBridge_res.r` below the marker
comment `GIF-derived delta tiles; ABin format 2`:

| Type   | ID        | Contents |
|--------|-----------|----------|
| `clut` | 2010      | the shared 256-entry palette |
| `ABin` | 2010      | header: count, w, h, dirty bounds, format 2 |
| `ABtm` | 2010      | per-frame delay in ticks |
| `ABbg` | 2010      | frame 0, PackBits per row |
| `ABfr` | 2010–2259 | per frame: changed 8×8 tiles, PackBits |

Regenerate from the GIF (needs Pillow and NumPy; uses `host/tools/gif_to_rez.py`):

    uv run --with pillow --with numpy python mac/about/encode_native.py

It writes `about_native.r` plus a validation report next to itself, and it replays
every frame transition before it reports `all_frame_transitions_verified`.
