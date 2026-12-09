"""Mark the exhibition's pictures: licence metadata and an invisible watermark (2026-12-07, operator: CC BY 4.0).

  exhibit_mark.py png  IN OUT --title T [--ai]      XMP (dc/xmpRights/cc/IPTC DigitalSourceType) + invisible watermark
  exhibit_mark.py gif  IN OUT --title T             GIF89a comment extension (Netscape 3 skips it; any GIF reader shows it)
  exhibit_mark.py check FILE                        read the watermark back -> the payload or "none"

Metadata states the licence; anyone can strip it. The watermark survives that, a JPEG re-encode and a format change,
not a resize or a crop (it sits on the 8x8 block grid). It is QIM on one mid-frequency DCT coefficient of the luma in
every 8x8 block, the 64-bit payload repeated over the picture and read back by majority vote.
It is NOT put into 1-bit pictures (SE/30): every changed pixel there is a visible pixel, so they carry metadata only.
--ai marks the picture as made by a generative model (IPTC trainedAlgorithmicMedia - the template); without it the
picture is compositeWithTrainedAlgorithmicMedia (drawn by an agent from that template).
"""
import argparse, struct, sys, zlib
import cv2, numpy as np
from PIL import Image

PAYLOAD = b"PFAB2026"                # 64 bits
Q = 18.0                             # QIM step on the DCT coefficient: larger = more robust, more visible
COEF = (3, 2)
AUTHOR = "Pit Förster (Idee, Auswahl) · gemalt von Claude über AppleBridge"
LICENSE = "https://creativecommons.org/licenses/by/4.0/"
RIGHTS = "CC BY 4.0 – Pit Förster / AppleBridge, Dezember 2026. Vorlage: KI-Bild (ChatGPT)."


def bits():
    return np.unpackbits(np.frombuffer(PAYLOAD, np.uint8))


def _blocks(y):
    h, w = (y.shape[0] // 8) * 8, (y.shape[1] // 8) * 8
    return [(r, c) for r in range(0, h, 8) for c in range(0, w, 8)]


def embed(rgb):
    ycc = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb).astype(np.float32)
    y = ycc[..., 0]
    b = bits()
    for i, (r, c) in enumerate(_blocks(y)):
        d = cv2.dct(y[r:r + 8, c:c + 8])
        v = d[COEF]
        off = Q / 2 if b[i % 64] else 0.0          # bit 0 on the lattice k*Q, bit 1 on k*Q + Q/2
        d[COEF] = np.round((v - off) / Q) * Q + off
        y[r:r + 8, c:c + 8] = cv2.idct(d)
    ycc[..., 0] = y
    return cv2.cvtColor(np.clip(np.round(ycc), 0, 255).astype(np.uint8), cv2.COLOR_YCrCb2RGB)


def extract(rgb):
    y = cv2.cvtColor(rgb, cv2.COLOR_RGB2YCrCb).astype(np.float32)[..., 0]
    votes = np.zeros(64)
    n = np.zeros(64)
    for i, (r, c) in enumerate(_blocks(y)):
        v = cv2.dct(y[r:r + 8, c:c + 8])[COEF]
        d0 = abs(v - np.round(v / Q) * Q)
        d1 = abs(v - Q / 2 - np.round((v - Q / 2) / Q) * Q)
        votes[i % 64] += d1 < d0
        n[i % 64] += 1
    frac = votes / np.maximum(n, 1)
    got = np.packbits((frac > 0.5).astype(np.uint8)).tobytes()
    conf = float(np.mean(np.abs(frac - 0.5)) * 2)     # 1 = every block agrees, 0 = noise
    return got, conf


def xmp(title, ai):
    src = "trainedAlgorithmicMedia" if ai else "compositeWithTrainedAlgorithmicMedia"
    e = lambda s: s.replace("&", "&amp;").replace("<", "&lt;")
    return f'''<?xpacket begin="﻿" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:xmpRights="http://ns.adobe.com/xap/1.0/rights/"
 xmlns:cc="http://creativecommons.org/ns#" xmlns:Iptc4xmpExt="http://iptc.org/std/Iptc4xmpExt/2008-02-29/">
<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{e(title)}</rdf:li></rdf:Alt></dc:title>
<dc:creator><rdf:Seq><rdf:li>{e(AUTHOR)}</rdf:li></rdf:Seq></dc:creator>
<dc:rights><rdf:Alt><rdf:li xml:lang="x-default">{e(RIGHTS)}</rdf:li></rdf:Alt></dc:rights>
<xmpRights:Marked>True</xmpRights:Marked><xmpRights:WebStatement>{LICENSE}</xmpRights:WebStatement>
<cc:license rdf:resource="{LICENSE}"/>
<Iptc4xmpExt:DigitalSourceType>http://cv.iptc.org/newscodes/digitalsourcetype/{src}</Iptc4xmpExt:DigitalSourceType>
</rdf:Description></rdf:RDF></x:xmpmeta>
<?xpacket end="w"?>'''


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)


def add_png_text(png, title, ai):
    """iTXt XML:com.adobe.xmp + tEXt Copyright, right after IHDR"""
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    ihdr_end = 8 + 12 + struct.unpack(">I", png[8:12])[0]
    it = _chunk(b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + xmp(title, ai).encode())
    tx = _chunk(b"tEXt", b"Copyright\x00" + RIGHTS.replace("–", "-").encode("latin-1", "replace"))
    return png[:ihdr_end] + it + tx + png[ihdr_end:]


def add_gif_comment(gif, title):
    assert gif[:6] in (b"GIF89a", b"GIF87a") and gif[-1:] == b"\x3b"
    text = f"{title}. {RIGHTS} {LICENSE}".replace("–", "-").encode("latin-1", "replace")
    blocks = b"".join(bytes([len(text[i:i + 255])]) + text[i:i + 255] for i in range(0, len(text), 255))
    return b"GIF89a" + gif[6:-1] + b"\x21\xfe" + blocks + b"\x00\x3b"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("mode", choices=["png", "gif", "check"])
    ap.add_argument("inp"); ap.add_argument("out", nargs="?")
    ap.add_argument("--title", default=""); ap.add_argument("--ai", action="store_true")
    ap.add_argument("--no-watermark", action="store_true")
    a = ap.parse_args()
    if a.mode == "check":
        got, conf = extract(np.array(Image.open(a.inp).convert("RGB")))
        print(f"{got!r} confidence {conf:.2f}", "MATCH" if got == PAYLOAD else "none")
        return
    if a.mode == "gif":
        open(a.out, "wb").write(add_gif_comment(open(a.inp, "rb").read(), a.title))
        return
    im = Image.open(a.inp)
    one_bit = im.mode == "1" or (im.mode in ("L", "P") and len(np.unique(np.array(im.convert("L")))) <= 2)
    rgb = np.array(im.convert("RGB"))
    if not (one_bit or a.no_watermark):
        rgb = embed(rgb)
    import io
    buf = io.BytesIO()
    Image.fromarray(rgb).convert("L" if one_bit else "RGB").save(buf, "PNG", optimize=True)
    open(a.out, "wb").write(add_png_text(buf.getvalue(), a.title, a.ai))
    print(a.out, "metadata only (1-bit)" if one_bit else "metadata + watermark")


if __name__ == "__main__":
    main()
