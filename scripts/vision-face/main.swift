import Foundation
import Vision
import AppKit

// Detect the primary face + left/right eye midpoints in images, printing one JSON object per image (one line each,
// in argument order) in top-left pixel coordinates. `vision-face a.jpg` prints one line; `vision-face a.jpg b.jpg ...`
// is batch mode, one process for many frames. Used by mc_visual.py for face/eye-locked cuts.
guard CommandLine.arguments.count >= 2 else {
    fputs("usage: vision-face <image> [<image> ...]\n", stderr)
    exit(2)
}

func toJSON(_ out: [String: Any]) -> String {
    if let data = try? JSONSerialization.data(withJSONObject: out, options: []),
       let str = String(data: data, encoding: .utf8) {
        return str
    }
    return "{\"ok\": false, \"why\": \"json error\"}"
}

func detect(_ path: String) -> String {
    guard let img = NSImage(contentsOfFile: path),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        return "{\"ok\": false, \"why\": \"could not load image\"}"
    }

    let W = Double(cg.width)
    let H = Double(cg.height)

    let req = VNDetectFaceLandmarksRequest()
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    do {
        try handler.perform([req])
    } catch {
        return "{\"ok\": false, \"why\": \"vision error\"}"
    }

    guard let faces = req.results, !faces.isEmpty else {
        return "{\"ok\": false, \"why\": \"no face\"}"
    }

    // Pick the largest face in frame
    let face = faces.max(by: { ($0.boundingBox.width * $0.boundingBox.height) < ($1.boundingBox.width * $1.boundingBox.height) })!
    let bb = face.boundingBox

    func toImgPt(_ p: CGPoint, in box: CGRect) -> [Double] {
        let nx = box.origin.x + p.x * box.size.width
        let ny = box.origin.y + p.y * box.size.height
        return [nx * W, (1.0 - ny) * H]
    }

    func regionMean(_ region: VNFaceLandmarkRegion2D?, in box: CGRect) -> [Double]? {
        guard let r = region, r.pointCount > 0 else { return nil }
        var sx = 0.0, sy = 0.0
        for p in r.normalizedPoints {
            sx += Double(p.x)
            sy += Double(p.y)
        }
        let n = Double(r.pointCount)
        return toImgPt(CGPoint(x: sx / n, y: sy / n), in: box)
    }

    let leftEye = regionMean(face.landmarks?.leftPupil ?? face.landmarks?.leftEye, in: bb)
    let rightEye = regionMean(face.landmarks?.rightPupil ?? face.landmarks?.rightEye, in: bb)

    let bx = Double(bb.origin.x) * W
    let by = (1.0 - Double(bb.origin.y + bb.size.height)) * H
    let bw = Double(bb.size.width) * W
    let bh = Double(bb.size.height) * H

    var out: [String: Any] = [
        "ok": true,
        "width": W,
        "height": H,
        "box": [bx, by, bw, bh],
    ]
    if let le = leftEye, let re = rightEye {
        out["eyes"] = [le, re]
    }
    return toJSON(out)
}

for p in CommandLine.arguments.dropFirst() {
    autoreleasepool {
        print(detect(p))
    }
}
