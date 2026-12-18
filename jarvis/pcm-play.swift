// pcm-play: plays raw audio from standard input as it arrives, so speech can start while
// the rest is still being generated.
//
//   pcm-play [sample-rate]      input: signed 16-bit little-endian mono PCM (default 24000 Hz)
//
// It exits when the input ends and everything has been played. Stopping it (SIGTERM)
// silences it at once. Built by jarvis/build-player.sh.
import AVFoundation

let rate = CommandLine.arguments.dropFirst().first.flatMap(Double.init) ?? 24000
let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate, channels: 1, interleaved: false)!
let engine = AVAudioEngine()
let player = AVAudioPlayerNode()
engine.attach(player)
engine.connect(player, to: engine.mainMixerNode, format: format)
do { try engine.start() } catch {
    FileHandle.standardError.write("pcm-play: \(error.localizedDescription)\n".data(using: .utf8)!)
    exit(1)
}

let pending = DispatchGroup()
let startAfter = Int(rate * 0.12)   // a short lead so the first chunks don't stutter
var queued = 0
var started = false
var carry = [UInt8]()               // an odd trailing byte waits for its other half

while true {
    let data = FileHandle.standardInput.availableData   // waits for input; empty at the end
    if data.isEmpty { break }
    carry.append(contentsOf: data)
    let frames = carry.count / 2
    if frames == 0 { continue }
    let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(frames))!
    buffer.frameLength = AVAudioFrameCount(frames)
    let out = buffer.floatChannelData![0]
    for i in 0..<frames {
        let sample = Int16(bitPattern: UInt16(carry[2 * i]) | UInt16(carry[2 * i + 1]) << 8)
        out[i] = Float(sample) / 32768
    }
    carry.removeFirst(frames * 2)
    pending.enter()
    player.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { _ in pending.leave() }
    queued += frames
    if !started && queued >= startAfter { player.play(); started = true }
}
if !started { player.play() }
pending.wait()
engine.stop()
