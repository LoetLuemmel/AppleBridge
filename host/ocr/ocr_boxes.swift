// ocr_boxes.swift — generic Vision OCR of a PNG (optionally a sub-rect, scaled up),
// prints one JSON object per recognised string: text, confidence, box in IMAGE pixels.
// Usage: ocr_boxes-bin <png> [x y w h] [scale]
import Foundation
import Vision
import CoreGraphics
import ImageIO
let args = CommandLine.arguments
guard args.count >= 2, let src = CGImageSourceCreateWithURL(URL(fileURLWithPath: args[1]) as CFURL, nil),
      let img0 = CGImageSourceCreateImageAtIndex(src, 0, nil) else { print("{\"error\":\"cannot read\"}"); exit(2) }
var ox = 0, oy = 0, img = img0
if args.count >= 6, let x = Int(args[2]), let y = Int(args[3]), let w = Int(args[4]), let h = Int(args[5]),
   let c = img0.cropping(to: CGRect(x: x, y: y, width: w, height: h)) { img = c; ox = x; oy = y }
let scale = args.count >= 7 ? (Int(args[6]) ?? 3) : 3
let W = img.width * scale, H = img.height * scale
let cs = CGColorSpaceCreateDeviceGray()
guard let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: W, space: cs, bitmapInfo: CGImageAlphaInfo.none.rawValue) else { exit(2) }
ctx.interpolationQuality = .none
ctx.draw(img, in: CGRect(x: 0, y: 0, width: W, height: H))
guard let big = ctx.makeImage() else { exit(2) }
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate; req.usesLanguageCorrection = false
try? VNImageRequestHandler(cgImage: big, options: [:]).perform([req])
func j(_ s: String) -> String { let d = try! JSONSerialization.data(withJSONObject: [s]); return String(String(data: d, encoding: .utf8)!.dropFirst().dropLast()) }
for o in (req.results ?? []) {
    guard let c = o.topCandidates(1).first else { continue }
    let b = o.boundingBox   // normalised, origin bottom-left
    let x = Int(b.minX * Double(img.width)) + ox, y = Int((1 - b.maxY) * Double(img.height)) + oy
    let w = Int(b.width * Double(img.width)), h = Int(b.height * Double(img.height))
    print("{\"text\":\(j(c.string)),\"conf\":\(String(format: "%.2f", c.confidence)),\"x\":\(x),\"y\":\(y),\"w\":\(w),\"h\":\(h)}")
}
