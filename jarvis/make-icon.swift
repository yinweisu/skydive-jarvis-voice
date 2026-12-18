// Draws the Jarvis app icon and writes it as a 1024-pixel PNG:
//   swift jarvis/make-icon.swift out.png
// jarvis/make-icon.sh turns that into jarvis/Jarvis.icns, which build.sh puts in the app.
import AppKit

let size = 1024
let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: size, pixelsHigh: size,
                           bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                           colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
let ctx = NSGraphicsContext.current!.cgContext

func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> CGColor {
    CGColor(srgbRed: r / 255, green: g / 255, blue: b / 255, alpha: a)
}
let space = CGColorSpace(name: CGColorSpace.sRGB)!

// Rounded tile on the macOS icon grid (824 pt tile in a 1024 pt canvas).
let tile = CGRect(x: 100, y: 100, width: 824, height: 824)
let tilePath = CGPath(roundedRect: tile, cornerWidth: 186, cornerHeight: 186, transform: nil)
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -12), blur: 28, color: rgb(0, 0, 0, 0.35))
ctx.addPath(tilePath)
ctx.setFillColor(rgb(10, 16, 30))
ctx.fillPath()
ctx.restoreGState()

ctx.saveGState()
ctx.addPath(tilePath)
ctx.clip()
let background = CGGradient(colorsSpace: space, colors: [rgb(28, 44, 78), rgb(8, 13, 26)] as CFArray,
                            locations: [0, 1])!
ctx.drawLinearGradient(background, start: CGPoint(x: 512, y: 924), end: CGPoint(x: 512, y: 100), options: [])
let glow = CGGradient(colorsSpace: space, colors: [rgb(64, 200, 255, 0.28), rgb(64, 200, 255, 0)] as CFArray,
                      locations: [0, 1])!
ctx.drawRadialGradient(glow, startCenter: CGPoint(x: 512, y: 512), startRadius: 0,
                       endCenter: CGPoint(x: 512, y: 512), endRadius: 400, options: [])
ctx.restoreGState()

// A thin ring around the voice.
ctx.saveGState()
ctx.setShadow(offset: .zero, blur: 24, color: rgb(80, 210, 255, 0.8))
ctx.setStrokeColor(rgb(120, 220, 255, 0.9))
ctx.setLineWidth(14)
ctx.strokeEllipse(in: CGRect(x: 512 - 292, y: 512 - 292, width: 584, height: 584))
ctx.restoreGState()

// The voice: five rounded bars.
let heights: [CGFloat] = [130, 270, 400, 270, 130]
let barWidth: CGFloat = 56
let gap: CGFloat = 34
let total = CGFloat(heights.count) * barWidth + CGFloat(heights.count - 1) * gap
let bars = CGGradient(colorsSpace: space, colors: [rgb(190, 240, 255), rgb(60, 190, 255)] as CFArray,
                      locations: [0, 1])!
for (i, h) in heights.enumerated() {
    let x = 512 - total / 2 + CGFloat(i) * (barWidth + gap)
    let rect = CGRect(x: x, y: 512 - h / 2, width: barWidth, height: h)
    let path = CGPath(roundedRect: rect, cornerWidth: barWidth / 2, cornerHeight: barWidth / 2, transform: nil)
    ctx.saveGState()
    ctx.setShadow(offset: .zero, blur: 22, color: rgb(80, 210, 255, 0.75))
    ctx.addPath(path)
    ctx.setFillColor(rgb(120, 220, 255))
    ctx.fillPath()
    ctx.restoreGState()
    ctx.saveGState()
    ctx.addPath(path)
    ctx.clip()
    ctx.drawLinearGradient(bars, start: CGPoint(x: 0, y: rect.maxY), end: CGPoint(x: 0, y: rect.minY), options: [])
    ctx.restoreGState()
}

NSGraphicsContext.current = nil
let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "icon.png"
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
