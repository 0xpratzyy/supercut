// Apple Vision text recognition: prints one line per recognised word: text<TAB>x0<TAB>y0<TAB>x1<TAB>y1 (pixels, top-left origin).
// macOS only, built into the OS, no download. Build: bash scripts/vision-ocr/build.sh
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count > 1, let img = NSImage(contentsOfFile: CommandLine.arguments[1]),
      let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { exit(2) }
let W = Double(cg.width), H = Double(cg.height)
let req = VNRecognizeTextRequest()
req.recognitionLevel = .accurate
req.usesLanguageCorrection = false
if #available(macOS 13.0, *) { req.revision = VNRecognizeTextRequestRevision2 }
req.usesCPUOnly = true
let handler = VNImageRequestHandler(cgImage: cg, options: [:])
try handler.perform([req])
for obs in req.results ?? [] {
    guard let cand = obs.topCandidates(1).first else { continue }
    let s = cand.string
    var idx = s.startIndex
    for part in s.split(separator: " ", omittingEmptySubsequences: true) {
        guard let r = s.range(of: part, range: idx..<s.endIndex) else { continue }
        idx = r.upperBound
        if let box = try? cand.boundingBox(for: r) {
            let b = box.boundingBox
            print("\(part)\t\(b.minX * W)\t\((1 - b.maxY) * H)\t\(b.maxX * W)\t\((1 - b.minY) * H)")
        }
    }
}
