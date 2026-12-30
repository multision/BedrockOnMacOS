import AppKit
import SwiftUI

// MARK: - App language (the launcher's own interface)

/// The standard macOS mechanism, the way Firefox and Telegram do it: the interface ships as
/// `.lproj` tables, the choice becomes the app's `AppleLanguages`, and macOS renders the whole
/// app in it at the next start — menu bar, dialogs, everything. English is the default applied
/// language; there is no Follow System. No runtime translation, no swizzles.
@MainActor
final class AppLanguageSettings: ObservableObject {
    static let shared = AppLanguageSettings()
    static let key = "appLanguage"

    /// The BCP-47 tag of a shipped localization, or "" for English (the default applied language)
    @Published var choice: String {
        didSet {
            guard choice != oldValue else { return }
            UserDefaults.standard.set(choice, forKey: Self.key)
            applyChoice()
        }
    }

    private init() {
        // One-time migration: choices saved by the earlier language builds (a German picked while
        // testing the old menus, say) would otherwise be re-applied forever. They are dropped once,
        // and this build starts from its default: English applied.
        if !UserDefaults.standard.bool(forKey: "languageEraV4") {
            UserDefaults.standard.removeObject(forKey: Self.key)
            UserDefaults.standard.set(true, forKey: "languageEraV4")
        }
        if !UserDefaults.standard.bool(forKey: "languageEraV5") {
            // eraV5: the master switch is gone — a language choice always applies. Drop the stored toggle.
            UserDefaults.standard.removeObject(forKey: "translation")
            UserDefaults.standard.set(true, forKey: "languageEraV5")
        }
        choice = UserDefaults.standard.string(forKey: Self.key) ?? ""
        // Self-healing defaults: this app's AppleLanguages is derived from the choice on every
        // start — an explicit choice is re-asserted, never drifted.
        applyChoice()
    }

    /// The applied language: English unless a language was picked — there is no Follow System.
    /// English is a real, applied choice, so the AppleLanguages key is only ever written with an
    /// explicit language, never removed and re-interpreted (which is how a stale per-app override
    /// used to resurface).
    var resolvedTag: String { choice.isEmpty ? "en" : choice }

    /// Write the applied language exactly the way System Settings → Language & Region →
    /// Applications does: the chosen language followed by the Mac's own list (minus the choice),
    /// so a language the tables lack falls through to the Mac's next language.
    func applyChoice() {
        let applied = resolvedTag
        let system = (CFPreferencesCopyAppValue("AppleLanguages" as CFString, kCFPreferencesAnyApplication) as? [String]) ?? []
        UserDefaults.standard.set([applied] + system.filter { $0 != applied }, forKey: "AppleLanguages")
        CFPreferencesAppSynchronize(kCFPreferencesCurrentApplication)
    }

    /// Reset settings & sign-out: back to English (the default applied language)
    func reset() { choice = "" }


    /// The languages the launcher ships, in catalog order (the menu lists exactly what it has)
    static var shipped: [LauncherLanguage] {
        LauncherLanguageCatalog.groups.flatMap(\.languages).filter { shippedTags.contains($0.tag) }
    }

    /// The App language menu: exactly what ships, catalog order — English (a real shipped
    /// localization) first. Before the en table existed, macOS had to guess which translation
    /// "en" meant, and its guess could land on German.
    static var menu: [LauncherLanguage] {
        shipped
    }
    /// The applied language's title (English by default — there is no Follow System)
    var menuValue: String {
        LauncherLanguageCatalog.language(for: resolvedTag)?.title ?? "English"
    }
}

// MARK: - General settings → Language panel

/// The LANGUAGE panel: the launcher's interface language.
struct LanguageSettingsRows: View {
    @ObservedObject private var app = AppLanguageSettings.shared

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(alignment: .center, spacing: 20) {
                VStack(alignment: .leading, spacing: 5) {
                    TText("App language").font(.system(size: 12, weight: .semibold))
                    LauncherNote("The language the launcher itself shows. macOS applies it to the whole app at its next start.")
                }.frame(maxWidth: .infinity, alignment: .leading)
                LauncherMenu(title: "", value: app.menuValue) {
                    ForEach(AppLanguageSettings.menu) { language in
                        LauncherMenuOption(language.title, selected: app.resolvedTag == language.tag) {
                            guard app.resolvedTag != language.tag else { return }
                            app.choice = language.tag
                            relaunchForLanguage()
                        }
                    }
                }.fixedSize().frame(width: 280, alignment: .trailing)
                    .accessibilityLabel("App language")
            }
        }
    }
}

enum LauncherLanguageCatalog {
    struct Group { let name: String; let languages: [LauncherLanguage] }

    static let groups: [Group] = [
        Group(name: "ENGLISH", languages: [
            lang("en", "en_US", "English", "English"),
            lang("en-GB", "en_GB", "English (UK)", "English (UK)"),
            lang("en-CA", "en_CA", "English (Canada)", "English (Canada)"),
            lang("en-AU", "en_AU", "English (Australia)", "English (Australia)"),
        ]),
        Group(name: "CHINESE", languages: [
            lang("zh-Hans", "zh_CN", "简体中文", "Chinese (Simplified)"),
            lang("zh-Hant", "zh_TW", "繁體中文", "Chinese (Traditional)"),
            lang("zh-HK", "zh_HK", "繁體中文（香港）", "Chinese (Hong Kong)"),
            lang("zh-MO", "zh_MO", "繁體中文（澳門）", "Chinese (Macao)"),
            lang("zh-SG", "zh_SG", "简体中文（新加坡）", "Chinese (Singapore)"),
            lang("yue", "zh_HK", "粵語", "Cantonese"),
            lang("wuu", "zh_CN", "上海閒話", "Wu (Shanghainese)"),
            lang("nan", "zh_TW", "閩南語", "Hokkien (Min Nan)"),
            lang("hak", "zh_TW", "客家話", "Hakka"),
            lang("gan", "zh_CN", "贛語", "Gan"),
            lang("cjy", "zh_CN", "晉語", "Jinyu"),
            lang("lzh", "zh_TW", "文言文", "Literary Chinese"),
        ]),
        Group(name: "ARABIC", languages: [
            lang("ar", "ar_SA", "العربية", "Arabic"),
        ]),
        Group(name: "EUROPEAN", languages: [
            lang("sq", "sq_AL", "Shqip", "Albanian"),
            lang("de", "de_DE", "Deutsch", "German"),
            lang("de-AT", "de_AT", "Deutsch (Österreich)", "German (Austria)"),
            lang("de-CH", "de_CH", "Deutsch (Schweiz)", "German (Switzerland)"),
            lang("fr", "fr_FR", "Français", "French"),
            lang("fr-CA", "fr_CA", "Français (Canada)", "French (Canada)"),
            lang("nl", "nl_NL", "Nederlands", "Dutch"),
            lang("nl-BE", "nl_BE", "Nederlands (België)", "Flemish"),
            lang("it", "it_IT", "Italiano", "Italian"),
            lang("es", "es_ES", "Español (España)", "Spanish (Spain)"),
            lang("es-MX", "es_MX", "Español (México)", "Spanish (Mexico)"),
            lang("es-AR", "es_AR", "Español (Argentina)", "Spanish (Argentina)"),
            lang("pt", "pt_PT", "Português (Portugal)", "Portuguese (Portugal)"),
            lang("pt-BR", "pt_BR", "Português (Brasil)", "Brazilian Portuguese"),
            lang("sv", "sv_SE", "Svenska", "Swedish"),
            lang("da", "da_DK", "Dansk", "Danish"),
            lang("nb", "nb_NO", "Norsk bokmål", "Norwegian"),
            lang("nn", "nn_NO", "Norsk nynorsk", "Norwegian (Nynorsk)"),
            lang("fi", "fi_FI", "Suomi", "Finnish"),
            lang("is", "is_IS", "Íslenska", "Icelandic"),
            lang("fo", "fo_FO", "Føroyskt", "Faroese"),
            lang("pl", "pl_PL", "Polski", "Polish"),
            lang("cs", "cs_CZ", "Čeština", "Czech"),
            lang("sk", "sk_SK", "Slovenčina", "Slovak"),
            lang("hu", "hu_HU", "Magyar", "Hungarian"),
            lang("ro", "ro_RO", "Română", "Romanian"),
            lang("bg", "bg_BG", "Български", "Bulgarian"),
            lang("uk", "uk_UA", "Українська", "Ukrainian"),
            lang("ru", "ru_RU", "Русский", "Russian"),
            lang("be", "be_BY", "Беларуская", "Belarusian"),
            lang("sr-Cyrl", "sr_RS", "Српски", "Serbian (Cyrillic)"),
            lang("sr-Latn", "sr_RS", "Srpski", "Serbian (Latin)"),
            lang("hr", "hr_HR", "Hrvatski", "Croatian"),
            lang("sl", "sl_SI", "Slovenščina", "Slovenian"),
            lang("bs", "bs_BA", "Bosanski", "Bosnian"),
            lang("mk", "mk_MK", "Македонски", "Macedonian"),
            lang("el", "el_GR", "Ελληνικά", "Greek"),
            lang("tr", "tr_TR", "Türkçe", "Turkish"),
            lang("et", "et_EE", "Eesti", "Estonian"),
            lang("lv", "lv_LV", "Latviešu", "Latvian"),
            lang("lt", "lt_LT", "Lietuvių", "Lithuanian"),
            lang("ga", "ga_IE", "Gaeilge", "Irish"),
            lang("gd", "gd_GB", "Gàidhlig", "Scottish Gaelic"),
            lang("cy", "cy_GB", "Cymraeg", "Welsh"),
            lang("br", "br_FR", "Brezhoneg", "Breton"),
            lang("eu", "eu_ES", "Euskara", "Basque"),
            lang("ca", "ca_ES", "Català", "Catalan"),
            lang("gl", "gl_ES", "Galego", "Galician"),
            lang("ast", "ast_ES", "Asturianu", "Asturian"),
            lang("mt", "mt_MT", "Malti", "Maltese"),
            lang("lb", "lb_LU", "Lëtzebuergesch", "Luxembourgish"),
        ]),
        Group(name: "MIDDLE EAST & CENTRAL ASIA", languages: [
            lang("he", "he_IL", "עברית", "Hebrew"),
            lang("fa", "fa_IR", "فارسی", "Persian"),
            lang("ps", "ps_AF", "پښتو", "Pashto"),
            lang("ku", "ku_TR", "Kurdî", "Kurdish"),
            lang("az", "az_AZ", "Azərbaycan", "Azerbaijani"),
            lang("kk", "kk_KZ", "Қазақша", "Kazakh"),
            lang("uz", "uz_UZ", "Oʻzbekcha", "Uzbek"),
            lang("ky", "ky_KG", "Кыргызча", "Kyrgyz"),
            lang("hy", "hy_AM", "Հայերեն", "Armenian"),
            lang("ka", "ka_GE", "ქართული", "Georgian"),
        ]),
        Group(name: "EAST ASIA", languages: [
            lang("ja", "ja_JP", "日本語", "Japanese"),
            lang("ko", "ko_KR", "한국어", "Korean"),
        ]),
        Group(name: "SOUTH & SOUTHEAST ASIA", languages: [
            lang("hi", "hi_IN", "हिन्दी", "Hindi"),
            lang("bn", "bn_BD", "বাংলা", "Bengali"),
            lang("bn-IN", "bn_IN", "বাংলা (ভারত)", "Bengali (India)"),
            lang("pa", "pa_IN", "ਪੰਜਾਬੀ", "Punjabi"),
            lang("gu", "gu_IN", "ગુજરાતી", "Gujarati"),
            lang("mr", "mr_IN", "मराठी", "Marathi"),
            lang("ta", "ta_IN", "தமிழ்", "Tamil"),
            lang("te", "te_IN", "తెలుగు", "Telugu"),
            lang("kn", "kn_IN", "ಕನ್ನಡ", "Kannada"),
            lang("ml", "ml_IN", "മലയാളം", "Malayalam"),
            lang("or", "or_IN", "ଓଡ଼ିଆ", "Odia"),
            lang("si", "si_LK", "සිංහල", "Sinhala"),
            lang("ne", "ne_NP", "नेपाली", "Nepali"),
            lang("th", "th_TH", "ไทย", "Thai"),
            lang("vi", "vi_VN", "Tiếng Việt", "Vietnamese"),
            lang("id", "id_ID", "Bahasa Indonesia", "Indonesian"),
            lang("ms", "ms_MY", "Bahasa Melayu", "Malay"),
            lang("fil", "tl_PH", "Filipino", "Filipino"),
            lang("km", "km_KH", "ភាសាខ្មែរ", "Khmer"),
            lang("lo", "lo_LA", "ລາວ", "Lao"),
            lang("my", "my_MM", "ဗမာစာ", "Burmese"),
        ]),
        Group(name: "AFRICA", languages: [
            lang("sw", "sw_KE", "Kiswahili", "Swahili"),
            lang("am", "am_ET", "አማርኛ", "Amharic"),
            lang("ha", "ha_NG", "Hausa", "Hausa"),
            lang("yo", "yo_NG", "Yorùbá", "Yoruba"),
            lang("ig", "ig_NG", "Igbo", "Igbo"),
            lang("af", "af_ZA", "Afrikaans", "Afrikaans"),
            lang("zu", "zu_ZA", "isiZulu", "Zulu"),
            lang("xh", "xh_ZA", "isiXhosa", "Xhosa"),
            lang("st", "st_ZA", "Sesotho", "Sesotho"),
        ]),
        Group(name: "PACIFIC & INDIGENOUS AMERICAS", languages: [
            lang("mi", "mi_NZ", "Te Reo Māori", "Māori"),
            lang("sm", "sm_WS", "Gagana Sāmoa", "Samoan"),
            lang("haw", "haw_US", "ʻŌlelo Hawaiʻi", "Hawaiian"),
            lang("chr", "chr_US", "ᏣᎳᎩ", "Cherokee"),
            lang("nv", "nv_US", "Diné bizaad", "Navajo"),
            lang("lkt", "lkt_US", "Lakȟótiyapi", "Lakota"),
            lang("gn", "gn_PY", "Avañe'ẽ", "Guarani"),
        ]),
    ]

    static func language(for tag: String) -> LauncherLanguage? {
        groups.flatMap(\.languages).first { $0.tag == tag }
    }

}


struct LauncherLanguage: Identifiable {
    let tag: String      // BCP-47, as macOS spells it (zh-Hans, zh-Hant, sr-Latn)
    let posix: String    // the locale id for the game's LANG (zh_CN); "" falls back to the tag's underscores
    let native: String
    let english: String
    var id: String { tag }
    var title: String { native == english ? native : native + " — " + english }
}

private func lang(_ tag: String, _ posix: String, _ native: String, _ english: String) -> LauncherLanguage {
    LauncherLanguage(tag: tag, posix: posix, native: native, english: english)
}

/// The tags the launcher ships `.lproj` tables for — AppLanguageSettings' menu lists exactly these.
extension AppLanguageSettings {
    static let shippedTags: Set<String> = [
        "en",
        "zh-Hans", "zh-Hant", "zh-HK", "ar", "fr-CA", "fr", "es", "es-MX", "de", "pt", "pt-BR",
        "ja", "ko", "it", "nl", "pl", "ru", "uk", "tr", "sv", "da", "nb", "fi",
        "cs", "hu", "ro", "bg", "el", "he", "hi", "id", "th", "vi", "sq",
    ]
}

/// A language was picked: quit and reopen, so the whole app — window, menu bar, dialogs — comes
/// up in that language immediately, on the Bedrock play screen (a fresh launch always opens there).
@MainActor
func relaunchForLanguage() {
    let path = Bundle.main.bundleURL.path
    let process = Process()
    process.executableURL = URL(fileURLWithPath: "/bin/sh")
    process.arguments = ["-c", "sleep 0.4; /usr/bin/open '\(path)'"]
    try? process.run()
    NSApp.terminate(nil)
}

/// The lookup behind every TText: the shipped table for the launch language answers first;
/// nothing else exists — there is no network translation. Not actor-isolated: the bundle
/// lookup is thread-safe, so computed titles on plain types can call it too.
func L(_ key: String) -> String {
    let localized = Bundle.main.localizedString(forKey: key, value: key, table: nil)
    return localized == key ? key : localized
}

/// The drop-in Text for UI literals (see L).
struct TText: View {
    let key: String
    let uppercased: Bool
    init(_ key: String, uppercased: Bool = false) {
        self.key = key
        self.uppercased = uppercased
    }
    var body: some View {
        Text(uppercased ? L(key).uppercased() : L(key))
    }
}
