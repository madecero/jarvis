// jarvis-audio: the microphone and speakers for Jarvis, through macOS voice processing.
//
// Playing Jarvis's voice and recording the microphone in ONE audio engine with voice
// processing on lets macOS subtract what it is playing from what it hears (the same echo
// cancellation calls use). That is what makes it possible to talk over Jarvis.
//
//   stdout  microphone audio: raw 16 kHz mono 16-bit PCM, continuous
//   stdin   commands, framed: 1 byte type, uint32 id, uint32 byte length, payload (little endian)
//             'P' play: payload is 24 kHz mono float32 PCM
//             'S' stop everything that is playing or queued
//   stderr  lines: "ready ...", "done <id>" when a play finishes or is stopped, "log ..."
//
// Build (install.sh does this): swiftc -O -swift-version 5 jarvis_audio.swift -o jarvis-audio
// Flag:  --no-aec   run without voice processing (for comparison tests)

import AVFoundation
import Foundation

let errOut = FileHandle.standardError
let errLock = NSLock()
func note(_ s: String) {
    errLock.lock()
    errOut.write((s + "\n").data(using: .utf8)!)
    errLock.unlock()
}

let useAEC = !CommandLine.arguments.contains("--no-aec")
let engine = AVAudioEngine()
let input = engine.inputNode

if useAEC {
    do {
        try input.setVoiceProcessingEnabled(true)
    } catch {
        note("log voice processing could not be enabled: \(error)")
        exit(2)
    }
    if #available(macOS 14.0, *) {
        // Leave other apps' audio (music, calls) as loud as macOS allows while this is running.
        input.voiceProcessingOtherAudioDuckingConfiguration =
            AVAudioVoiceProcessingOtherAudioDuckingConfiguration(enableAdvancedDucking: false, duckingLevel: .min)
    }
}

let player = AVAudioPlayerNode()
engine.attach(player)
let playFormat = AVAudioFormat(standardFormatWithSampleRate: 24000, channels: 1)!
engine.connect(player, to: engine.mainMixerNode, format: playFormat)

let inFormat = input.outputFormat(forBus: 0)
guard inFormat.sampleRate > 0, inFormat.channelCount > 0 else {
    note("log no usable microphone format")
    exit(3)
}
// The microphone can arrive with several channels; channel 0 is the processed voice.
let monoFormat = AVAudioFormat(standardFormatWithSampleRate: inFormat.sampleRate, channels: 1)!
let outFormat = AVAudioFormat(commonFormat: .pcmFormatInt16, sampleRate: 16000, channels: 1, interleaved: true)!
guard let converter = AVAudioConverter(from: monoFormat, to: outFormat) else {
    note("log could not build the sample rate converter")
    exit(3)
}

input.installTap(onBus: 0, bufferSize: 2048, format: inFormat) { buf, _ in
    guard let src = buf.floatChannelData, buf.frameLength > 0 else { return }
    let n = buf.frameLength
    guard let mono = AVAudioPCMBuffer(pcmFormat: monoFormat, frameCapacity: n) else { return }
    mono.frameLength = n
    memcpy(mono.floatChannelData![0], src[0], Int(n) * MemoryLayout<Float>.size)
    let capacity = AVAudioFrameCount(Double(n) * 16000.0 / inFormat.sampleRate) + 64
    guard let out = AVAudioPCMBuffer(pcmFormat: outFormat, frameCapacity: capacity) else { return }
    var fed = false
    var convError: NSError?
    converter.convert(to: out, error: &convError) { _, status in
        if fed {
            status.pointee = .noDataNow
            return nil
        }
        fed = true
        status.pointee = .haveData
        return mono
    }
    if out.frameLength > 0, let p = out.int16ChannelData {
        var left = Int(out.frameLength) * 2
        var ptr = UnsafeRawPointer(p[0])
        while left > 0 {
            let w = write(1, ptr, left)
            if w <= 0 { exit(0) }      // the reader went away
            left -= w
            ptr += w
        }
    }
}

// A changed audio device (headphones in or out) invalidates the engine: exit and get restarted.
NotificationCenter.default.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: nil) { _ in
    note("log audio configuration changed")
    exit(75)
}

do {
    engine.prepare()
    try engine.start()
} catch {
    note("log audio engine failed to start: \(error)")
    exit(4)
}
player.play()
note("ready aec=\(useAEC) mic=\(Int(inFormat.sampleRate))Hz/\(inFormat.channelCount)ch")

let stdinHandle = FileHandle.standardInput
func readExact(_ n: Int) -> Data? {
    var d = Data()
    while d.count < n {
        let chunk = stdinHandle.readData(ofLength: n - d.count)
        if chunk.isEmpty { return nil }
        d.append(chunk)
    }
    return d
}
func u32(_ d: Data, _ at: Int) -> UInt32 {
    return d.subdata(in: at..<(at + 4)).withUnsafeBytes { $0.loadUnaligned(as: UInt32.self) }
}

Thread.detachNewThread {
    while true {
        guard let header = readExact(9) else { exit(0) }
        let type = header[0]
        let id = u32(header, 1)
        let length = Int(u32(header, 5))
        var payload = Data()
        if length > 0 {
            guard let p = readExact(length) else { exit(0) }
            payload = p
        }
        if type == UInt8(ascii: "P") {
            let frames = AVAudioFrameCount(length / 4)
            guard frames > 0, let buf = AVAudioPCMBuffer(pcmFormat: playFormat, frameCapacity: frames) else {
                note("done \(id)")
                continue
            }
            buf.frameLength = frames
            payload.withUnsafeBytes { raw in
                _ = memcpy(buf.floatChannelData![0], raw.baseAddress!, Int(frames) * 4)
            }
            player.scheduleBuffer(buf, completionCallbackType: .dataPlayedBack) { _ in note("done \(id)") }
            if !player.isPlaying { player.play() }
        } else if type == UInt8(ascii: "S") {
            player.stop()       // fires "done" for everything queued
            player.play()
        }
    }
}

RunLoop.main.run()
