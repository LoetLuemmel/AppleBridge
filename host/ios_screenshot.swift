// One frame of an iOS device's screen over USB, the way QuickTime gets it (2026-12-18, PocketShaver on the iPad).
//
// Usage: ios_screenshot <out.png> <udid-or-name-substring> [--size W H] [--crop X Y W H] [--wait SECONDS]
//
// iPadOS 17 removed the screenshotr lockdown service (idevicescreenshot: "Invalid service"), and the DVT road
// (pymobiledevice3) needs a root tunnel. CoreMediaIO, once allowed to, publishes a USB-attached iOS device's screen
// as an ordinary capture device - no root, no password, and independent of anything running on the device, which
// is the point: it answers while the guest's daemon is blocked. --size scales the frame (to the guest's own size,
// so coordinates are guest coordinates), --crop then cuts a rectangle in those coordinates.
// Exit codes: 0 written, 2 no device, 3 cannot open it, 4 no frame, 5 cannot write, 64 usage.
import AVFoundation
import CoreMediaIO
import CoreImage
import AppKit

func fail(_ code: Int32, _ msg: String) -> Never {
    FileHandle.standardError.write((msg + "\n").data(using: .utf8)!)
    exit(code)
}

var args = Array(CommandLine.arguments.dropFirst())
var size: (Int, Int)? = nil
var crop: (Int, Int, Int, Int)? = nil
var wait = 20.0
func ints(_ n: Int, after i: Int) -> [Int] {
    guard i + n < args.count else { fail(64, "\(args[i]) needs \(n) numbers") }
    return (1...n).map { k -> Int in
        guard let v = Int(args[i + k]) else { fail(64, "\(args[i]): not a number: \(args[i + k])") }
        return v
    }
}
var positional: [String] = []
var i = 0
while i < args.count {
    switch args[i] {
    case "--size": let v = ints(2, after: i); size = (v[0], v[1]); i += 3
    case "--crop": let v = ints(4, after: i); crop = (v[0], v[1], v[2], v[3]); i += 5
    case "--wait": wait = Double(ints(1, after: i)[0]); i += 2
    default: positional.append(args[i]); i += 1
    }
}
guard positional.count == 2 else {
    fail(64, "usage: ios_screenshot <out.png> <udid-or-name> [--size W H] [--crop X Y W H] [--wait S]")
}
let out = positional[0], want = positional[1]

var prop = CMIOObjectPropertyAddress(
    mSelector: CMIOObjectPropertySelector(kCMIOHardwarePropertyAllowScreenCaptureDevices),
    mScope: CMIOObjectPropertyScope(kCMIOObjectPropertyScopeGlobal),
    mElement: CMIOObjectPropertyElement(kCMIOObjectPropertyElementMain))
var allow: UInt32 = 1
CMIOObjectSetPropertyData(CMIOObjectID(kCMIOObjectSystemObject), &prop, 0, nil,
                          UInt32(MemoryLayout<UInt32>.size), &allow)

func screens() -> [AVCaptureDevice] {
    AVCaptureDevice.DiscoverySession(deviceTypes: [.external], mediaType: .muxed, position: .unspecified).devices
}
// The device appears a moment after the property is set, and may take longer right after a previous capture
// closed (measured: missed within 10 s once, back-to-back; found every time with 5 s between runs).
var device: AVCaptureDevice? = nil
let deadline = Date().addingTimeInterval(wait)
while device == nil && Date() < deadline {
    device = screens().first { $0.uniqueID.contains(want) || $0.localizedName == want }
    if device == nil { RunLoop.current.run(until: Date().addingTimeInterval(0.5)) }
}
guard let found = device else {
    let seen = screens().map { "\($0.localizedName) (\($0.uniqueID))" }.joined(separator: ", ")
    fail(2, "no USB screen-capture device matching \(want) within \(Int(wait)) s; seen: \(seen.isEmpty ? "none" : seen)")
}

final class Grab: NSObject, AVCaptureVideoDataOutputSampleBufferDelegate {
    var frames = 0
    func captureOutput(_ o: AVCaptureOutput, didOutput sb: CMSampleBuffer, from c: AVCaptureConnection) {
        frames += 1
        if frames < 5 { return }                     // the first frames of a new stream can be stale or black
        guard let px = CMSampleBufferGetImageBuffer(sb) else { return }
        var img = CIImage(cvPixelBuffer: px)
        let w0 = img.extent.width, h0 = img.extent.height
        if let s = size {
            img = img.transformed(by: CGAffineTransform(scaleX: CGFloat(s.0) / w0, y: CGFloat(s.1) / h0))
        }
        if let r = crop {                           // top-left origin, like the guest's; CoreImage's is bottom-left
            let H = img.extent.height
            img = img.cropped(to: CGRect(x: CGFloat(r.0), y: H - CGFloat(r.1 + r.3),
                                         width: CGFloat(r.2), height: CGFloat(r.3)))
            img = img.transformed(by: CGAffineTransform(translationX: -img.extent.minX, y: -img.extent.minY))
        }
        let ctx = CIContext()
        guard let cg = ctx.createCGImage(img, from: img.extent) else { fail(5, "cannot render the frame") }
        let rep = NSBitmapImageRep(cgImage: cg)
        guard let png = rep.representation(using: .png, properties: [:]),
              (try? png.write(to: URL(fileURLWithPath: out))) != nil else { fail(5, "cannot write \(out)") }
        print("\(rep.pixelsWide)x\(rep.pixelsHigh) from \(Int(w0))x\(Int(h0))")
        exit(0)
    }
}
let dev = found
let session = AVCaptureSession()
do { session.addInput(try AVCaptureDeviceInput(device: dev)) } catch { fail(3, "cannot open \(dev.localizedName): \(error)") }
let output = AVCaptureVideoDataOutput()
output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
let grab = Grab()
output.setSampleBufferDelegate(grab, queue: DispatchQueue(label: "grab"))
session.addOutput(output)
session.startRunning()
RunLoop.current.run(until: Date().addingTimeInterval(15))
fail(4, "no frame from \(dev.localizedName) within 15 s (is the device asleep?)")
