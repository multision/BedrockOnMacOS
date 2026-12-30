// Apple Translation engine — the native, offline, unlimited translator (macOS 26+).
// Reads one JSON object from stdin:  {"target": "<BCP-47 tag>", "strings": ["...", ...]}
// Writes one JSON array of translated strings to stdout, or {"error": "..."} on failure.
//
// Build (on the Mac, once):
//   swiftc -O scripts/apple-translate.swift -o scripts/apple-translate
// The pipeline calls it automatically:  python3 scripts/translate-catalog.py --apple ar
//
// Written against the per-string session API (translate(_ string: String)), which every
// macOS 26 SDK ships; newer SDKs add a batch variant, but per-string works everywhere.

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
        var out: [String] = []
        for text in decoded.strings {
            let response = try await session.translate(text)
            out.append(response.targetText)
        }
        let json = try JSONSerialization.data(withJSONObject: out)
        FileHandle.standardOutput.write(json)
    } catch {
        fail(String(describing: error).replacingOccurrences(of: "\"", with: "'"))
    }
} else {
    fail("Apple Translation needs macOS 26 or newer")
}
