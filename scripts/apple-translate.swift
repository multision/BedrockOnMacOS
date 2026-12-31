// Apple Translation engine — the native, offline, unlimited translator (macOS 26+).
// Reads one JSON object from stdin:  {"target": "<BCP-47 tag>", "strings": ["...", ...]}
// Writes one JSON array of translated strings to stdout, or {"error": "..."} on failure.
//
// Build (on the Mac, once):
//   swiftc -O scripts/apple-translate.swift -o scripts/apple-translate
// The pipeline calls it automatically:  python3 scripts/translate-catalog.py --apple ar
//
// Uses the batch session API so one warm TranslationSession handles groups of strings instead
// of awaiting one translation at a time. The caller keeps each process to a few hundred strings.

import Foundation
import Translation

struct Input: Decodable {
    let target: String
    let strings: [String]
}

func fail(_ message: String) -> Never {
    let json = "{\"error\": \"\(message)\"}"
    FileHandle.standardOutput.write(json.data(using: .utf8)!)
    exit(4)
}

let data = FileHandle.standardInput.readDataToEndOfFile()
guard let decoded = try? JSONDecoder().decode(Input.self, from: data),
      !decoded.strings.isEmpty else {
    fail("bad input")
}

// single-file swiftc builds run this file as top-level code, so the engine lives at the
// top level directly (no @main) and gates the macOS-26-only API with an availability check
if #available(macOS 26.0, *) {
    do {
        let source = Locale.Language(languageCode: "en")
        let target = Locale.Language(identifier: decoded.target)
        let session = TranslationSession(installedSource: source, target: target)
        var out = [String?](repeating: nil, count: decoded.strings.count)
        for start in stride(from: 0, to: decoded.strings.count, by: 100) {
            let end = min(start + 100, decoded.strings.count)
            let requests = (start..<end).map { index in
                TranslationSession.Request(sourceText: decoded.strings[index], clientIdentifier: String(index))
            }
            let responses = try await session.translations(from: requests)
            for response in responses {
                guard let id = response.clientIdentifier, let index = Int(id), index >= start, index < end else {
                    fail("invalid translation response identifier")
                }
                out[index] = response.targetText
            }
        }
        guard out.allSatisfy({ $0 != nil }) else {
            fail("incomplete translation batch")
        }
        let json = try JSONSerialization.data(withJSONObject: out.map { $0! })
        FileHandle.standardOutput.write(json)
    } catch {
        fail(String(describing: error).replacingOccurrences(of: "\"", with: "'"))
    }
} else {
    fail("Apple Translation needs macOS 26 or newer")
}
