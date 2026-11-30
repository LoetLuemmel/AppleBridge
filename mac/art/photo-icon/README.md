# Photographic daemon icon: how to rebuild it

Chosen 2026-11-30 on the dev2019 desktop (draft "version 9", with a separately designed 16×16).
Sources and licence: [ATTRIBUTION.md](ATTRIBUTION.md).

```sh
cd mac/art/photo-icon
# 32x32 (version 9)
BRIDGE=photo SE30=natural MX=61 MY=189 MH=270 TOWER=30 CABLE=24 \
  uv run --with pillow python photo_light.py Se30_Danamania_CC-BY-SA-2.5.jpg haer_bay_bridge_tower_PD.jpg out32/
# 16x16 (designed small: bold members, the case lifted)
SMALL=1 SE30GAMMA=0.55 BRIDGE=photo SE30=natural MX=90 MY=150 MH=340 \
  uv run --with pillow python photo_light.py Se30_Danamania_CC-BY-SA-2.5.jpg haer_bay_bridge_tower_PD.jpg out16/
```

Each run writes `src.png` (the 512 px composite), `i32.png`/`i16.png` and `photo_icon_light.r` (a custom-icon
test file, ID −16455). `mac/AppleBridge_icon.r` holds the shipped family (ID 128): `icl8` from out32, `ics8`
from out16, the 1-bit icons from `bw32.txt` (the dark parts of the colour icon plus an outline along the mask)
and `bw16_hand.txt` (drawn by hand); the 16×16 mask is the union of the colour mask and `bw16_mask.txt`,
and the 24 colour pixels only the hand mask covers are filled navy (bridge) or dark grey (base).

Test an icon in the real Finder before committing it: Rez the `.r` into a file, `SetFile -a C`, move it to
the Desktop Folder, and judge it there, next to the other icons.
