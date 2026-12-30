// jarvis-micwatch: tells Jarvis which programs are recording from a microphone right now.
//
// Jarvis lets go of the microphone whenever another program (Teams, a browser in a Meet call, Zoom,
// FaceTime...) starts using one, and takes it back when they stop. This watcher only reads CoreAudio's
// list of audio clients; it never opens a microphone itself and needs no permission.
//
//   stdout  one line each time the set changes (and once at the start):
//             "in"                                  nobody is recording
//             "in 123:com.microsoft.teams2 456:"    pid:bundle id of each recorder (bundle id may be empty)
//
// Build (install.sh does this): swiftc -O -swift-version 5 jarvis_micwatch.swift -o jarvis-micwatch
// Flags: --once     print the current state and exit
//        --all      with --once, also list programs that are only playing sound

import CoreAudio
import Foundation

func address(_ selector: AudioObjectPropertySelector) -> AudioObjectPropertyAddress {
    return AudioObjectPropertyAddress(mSelector: selector, mScope: kAudioObjectPropertyScopeGlobal,
                                      mElement: kAudioObjectPropertyElementMain)
}

func number(_ obj: AudioObjectID, _ selector: AudioObjectPropertySelector) -> UInt32? {
    var addr = address(selector)
    var value: UInt32 = 0
    var size = UInt32(MemoryLayout<UInt32>.size)
    return AudioObjectGetPropertyData(obj, &addr, 0, nil, &size, &value) == noErr ? value : nil
}

func pid(_ obj: AudioObjectID) -> pid_t? {
    var addr = address(kAudioProcessPropertyPID)
    var value: pid_t = 0
    var size = UInt32(MemoryLayout<pid_t>.size)
    return AudioObjectGetPropertyData(obj, &addr, 0, nil, &size, &value) == noErr ? value : nil
}

func bundle(_ obj: AudioObjectID) -> String {
    var addr = address(kAudioProcessPropertyBundleID)
    var value: Unmanaged<CFString>?
    var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
    guard AudioObjectGetPropertyData(obj, &addr, 0, nil, &size, &value) == noErr, let v = value else { return "" }
    return (v.takeRetainedValue() as String).replacingOccurrences(of: " ", with: "_")
}

func clients() -> [AudioObjectID] {
    var addr = address(kAudioHardwarePropertyProcessObjectList)
    var size: UInt32 = 0
    let system = AudioObjectID(kAudioObjectSystemObject)
    guard AudioObjectGetPropertyDataSize(system, &addr, 0, nil, &size) == noErr, size > 0 else { return [] }
    var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    guard AudioObjectGetPropertyData(system, &addr, 0, nil, &size, &ids) == noErr else { return [] }
    return Array(ids.prefix(Int(size) / MemoryLayout<AudioObjectID>.size))
}

let me = getpid()

func recorders(_ selector: AudioObjectPropertySelector) -> [String] {
    var found: [String] = []
    for obj in clients() {
        guard number(obj, selector) == 1, let p = pid(obj), p != me else { continue }
        found.append("\(p):\(bundle(obj))")
    }
    return found.sorted()
}

func emit(_ s: String) {
    FileHandle.standardOutput.write((s + "\n").data(using: .utf8)!)
}

if CommandLine.arguments.contains("--once") {
    emit((["in"] + recorders(kAudioProcessPropertyIsRunningInput)).joined(separator: " "))
    if CommandLine.arguments.contains("--all") {
        emit((["out"] + recorders(kAudioProcessPropertyIsRunningOutput)).joined(separator: " "))
    }
    exit(0)
}

signal(SIGPIPE, SIG_DFL)        // the reader went away: stop
var last: String? = nil
while true {
    let now = (["in"] + recorders(kAudioProcessPropertyIsRunningInput)).joined(separator: " ")
    if now != last {
        emit(now)
        last = now
    }
    usleep(400_000)
}
