import AppKit
import SwiftUI
import WebKit

enum MarketplaceCategory: String, CaseIterable, Identifiable {
    case featured, addOns, skinPacks, texturePacks, mashUpPacks, adventureMaps, miniGames, survivalSpawns

    var id: String { rawValue }
    var title: String {
        switch self {
        case .featured: "Featured"
        case .addOns: "Add-Ons"
        case .skinPacks: "Skin Packs"
        case .texturePacks: "Texture Packs"
        case .mashUpPacks: "Mash-Up Packs"
        case .adventureMaps: "Adventure Maps"
        case .miniGames: "Mini Games"
        case .survivalSpawns: "Survival Spawns"
        }
    }
    var path: String {
        switch self {
        case .featured: "/en-us/marketplace"
        case .addOns: "/en-us/marketplace/category/add-ons"
        case .skinPacks: "/en-us/marketplace/category/skin-packs"
        case .texturePacks: "/en-us/marketplace/category/texture-packs"
        case .mashUpPacks: "/en-us/marketplace/category/mashup-packs"
        case .adventureMaps: "/en-us/marketplace/category/adventure-maps"
        case .miniGames: "/en-us/marketplace/category/mini-games"
        case .survivalSpawns: "/en-us/marketplace/category/survival-spawns"
        }
    }
}

struct MarketplacePage: View {
    @EnvironmentObject private var model: LauncherModel
    @StateObject private var browser = MarketplaceBrowser()
    @State private var searchText = ""
    let navigate: (LauncherPage) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            HStack(spacing: 10) {
                Button { browser.goBack() } label: {
                    Image(systemName: "chevron.left")
                        .frame(width: 42, height: 42)
                }
                .buttonStyle(.plain)
                .foregroundStyle(browser.canGoBack ? LauncherTheme.text : LauncherTheme.muted)
                .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(LauncherTheme.border))
                .disabled(!browser.canGoBack)
                .help("Back")
                .accessibilityLabel("Back")

                HStack(spacing: 10) {
                    Image(systemName: "magnifyingglass")
                        .foregroundStyle(LauncherTheme.muted)
                    TextField("Search Marketplace", text: $searchText)
                        .textFieldStyle(.plain)
                        .onSubmit { browser.search(searchText) }
                        .accessibilityLabel("Search Marketplace")
                    Button { browser.search(searchText) } label: {
                        Image(systemName: "arrow.right.circle.fill")
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(LauncherTheme.mint)
                    .help("Search Marketplace")
                    .accessibilityLabel("Search Marketplace")
                }
                .padding(.horizontal, 14)
                .frame(height: 42)
                .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(LauncherTheme.border))
                .frame(maxWidth: .infinity)

                HStack(spacing: 10) {
                    PlayerPortrait(name: model.effectiveAccountName, imagePath: model.playerImagePath,
                                   skin: model.showingSkin, size: 34, online: model.effectiveAccountID != nil)
                    VStack(alignment: .leading, spacing: 3) {
                        Text(model.effectiveAccountName)
                            .font(.system(size: 11, weight: .semibold))
                            .lineLimit(1)
                        Text(model.effectiveAccountID == nil ? "Xbox account not selected" : "Website sign-in is separate")
                            .font(.system(size: 9, weight: .medium))
                            .foregroundStyle(LauncherTheme.muted)
                            .lineLimit(1)
                    }
                    Button("Accounts") { navigate(.accounts) }
                        .buttonStyle(LauncherButtonStyle())
                        .help("Manage Xbox accounts")
                }
                .padding(.horizontal, 12)
                .frame(height: 54)
                .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(LauncherTheme.border))
            }

            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(MarketplaceCategory.allCases) { category in
                        let selected = browser.selectedCategory == category
                        Button { browser.open(category) } label: {
                            Text(category.title)
                                .font(.system(size: 10, weight: .semibold))
                                .foregroundStyle(selected ? LauncherTheme.mint : LauncherTheme.muted)
                                .padding(.horizontal, 13)
                                .frame(height: 32)
                                .background(selected ? LauncherTheme.mint.opacity(0.12) : LauncherTheme.surface, in: Capsule())
                                .overlay(Capsule().strokeBorder(selected ? LauncherTheme.mint.opacity(0.42) : LauncherTheme.border))
                        }
                        .buttonStyle(.plain)
                        .help("Browse " + category.title)
                    }
                }
            }

            HStack(alignment: .top, spacing: 10) {
                Image(systemName: "lock.shield.fill")
                    .font(.system(size: 14, weight: .semibold))
                    .foregroundStyle(LauncherTheme.mint)
                    .padding(.top, 1)
                VStack(alignment: .leading, spacing: 4) {
                    TText("Official Minecraft Marketplace")
                        .font(.system(size: 10, weight: .bold))
                    TText("Sign in with the Microsoft account you use in Minecraft. Checkout stays on Minecraft's official site; Blockintosh never receives payment details. This build's game-side paid-content licensing is unsupported, so purchased items may not be usable here. Payment options, including Apple Pay, are controlled by the official checkout.")
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(LauncherTheme.muted)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 0)
            }
            .padding(12)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: marketplaceCornerRadius, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: marketplaceCornerRadius, style: .continuous).strokeBorder(LauncherTheme.border))

            ZStack(alignment: .top) {
                MarketplaceWebContent(webView: browser.webView)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .clipShape(RoundedRectangle(cornerRadius: marketplaceCornerRadius, style: .continuous))
                    .overlay(RoundedRectangle(cornerRadius: marketplaceCornerRadius, style: .continuous).strokeBorder(LauncherTheme.border))

                if browser.isLoading {
                    HStack(spacing: 8) {
                        ProgressView().controlSize(.small)
                        TText("Loading official Marketplace…")
                            .font(.system(size: 10, weight: .medium))
                    }
                    .padding(.horizontal, 12).padding(.vertical, 8)
                    .background(LauncherTheme.surface.opacity(0.95), in: Capsule())
                    .padding(12)
                }

                if browser.failedToLoad {
                    HStack(spacing: 10) {
                        Image(systemName: "exclamationmark.triangle")
                        TText("The official Marketplace page couldn't be loaded. Check your connection and retry.")
                            .font(.system(size: 10, weight: .medium))
                        Button("Retry") { browser.reload() }.buttonStyle(LauncherButtonStyle())
                    }
                    .padding(12)
                    .background(LauncherTheme.surface, in: RoundedRectangle(cornerRadius: marketplaceCornerRadius, style: .continuous))
                    .padding(12)
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .padding(.horizontal, LauncherLook.radius(40, 32))
        .padding(.top, LauncherLook.radius(30, 24))
        .padding(.bottom, 24)
    }

    private var marketplaceCornerRadius: CGFloat {
        LauncherLook.radius(12, LauncherGlass.radius(4, glass: 22))
    }

}

@MainActor
private final class MarketplaceBrowser: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    @Published private(set) var canGoBack = false
    @Published private(set) var selectedCategory: MarketplaceCategory? = .featured
    @Published private(set) var isLoading = true
    @Published private(set) var failedToLoad = false
    let webView: WKWebView

    private static let marketplaceURL = URL(string: "https://www.minecraft.net/en-us/marketplace")!

    override init() {
        let configuration = WKWebViewConfiguration()
        // Use native launcher controls for search, account and categories; keep official listings and checkout in WebKit.
        configuration.userContentController.addUserScript(WKUserScript(source: """
            (() => {
                const host = window.location.hostname.toLowerCase();
                if (host !== "minecraft.net" && !host.endsWith(".minecraft.net")) return;
                const style = document.createElement("style");
                style.textContent = 'header.MC_globalHeaderA, header[aria-label="Header Landmark"], .MC_marketplaceHeroA_search, .MC_linkListC, footer.MC_globalFooterA { display: none !important; }';
                (document.head || document.documentElement).appendChild(style);

                const hideBedrockPromo = () => {
                    if (!document.body) return;
                    for (const element of document.querySelectorAll("body *")) {
                        const text = (element.textContent || "").replace(/\\s+/g, " ").trim();
                        const normalized = text.toLowerCase().replace(/[’']/g, "");
                        if (!/\\bdont own (?:minecraft )?bedrock yet\\b/.test(normalized) || text.length > 350) continue;
                        let target = element;
                        while (target.parentElement && target.parentElement !== document.body) {
                            const parent = target.parentElement;
                            const parentText = (parent.textContent || "").replace(/\\s+/g, " ").trim();
                            if (parentText.length > 500) break;
                            target = parent;
                            if (target.tagName === "SECTION" || target.tagName === "ASIDE") break;
                        }
                        target.dataset.blockintoshBedrockPromoHidden = "true";
                        target.style.setProperty("display", "none", "important");
                    }
                };
                let promoCheckQueued = false;
                const schedulePromoCheck = () => {
                    if (promoCheckQueued) return;
                    promoCheckQueued = true;
                    requestAnimationFrame(() => {
                        promoCheckQueued = false;
                        hideBedrockPromo();
                    });
                };
                const observerTarget = document.documentElement;
                if (observerTarget) new MutationObserver(schedulePromoCheck).observe(observerTarget, {
                    childList: true, subtree: true, characterData: true
                });
                hideBedrockPromo();
            })();
            """, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        // Microsoft sign-in and checkout remain in WebKit's private-to-this-app cookie store;
        // the launcher never reads credentials, form contents or payment data.
        configuration.websiteDataStore = .default()
        webView = WKWebView(frame: .zero, configuration: configuration)
        super.init()
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.pageZoom = 0.75
        webView.allowsBackForwardNavigationGestures = true
        webView.load(URLRequest(url: Self.marketplaceURL))
    }

    func open(_ category: MarketplaceCategory) {
        guard var components = URLComponents(url: Self.marketplaceURL, resolvingAgainstBaseURL: false) else { return }
        components.path = category.path
        components.queryItems = nil
        components.fragment = nil
        guard let url = components.url else { return }
        selectedCategory = category
        failedToLoad = false
        isLoading = true
        webView.load(URLRequest(url: url))
    }

    func goBack() {
        if webView.canGoBack { webView.goBack() }
    }

    private func updateNavigationState() {
        canGoBack = webView.canGoBack
    }

    func search(_ query: String) {
        let query = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !query.isEmpty,
              var components = URLComponents(url: Self.marketplaceURL, resolvingAgainstBaseURL: false) else { return }
        components.path = "/en-us/search"
        components.queryItems = [
            URLQueryItem(name: "q", value: query),
            URLQueryItem(name: "tabs", value: "{\"searchApp\":2}"),
            URLQueryItem(name: "sort", value: "{\"marketplace\":\"Relevance\"}")
        ]
        components.fragment = "main-content"
        guard let url = components.url else { return }
        selectedCategory = nil
        failedToLoad = false
        isLoading = true
        webView.load(URLRequest(url: url))
    }

    func reload() {
        failedToLoad = false
        isLoading = true
        webView.reload()
    }

    private func recordFailure(_ error: Error) {
        isLoading = false
        failedToLoad = (error as NSError).code != NSURLErrorCancelled
        updateNavigationState()
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        // Keep web content and checkout on encrypted web origins; never let a page invoke an app URL scheme.
        guard navigationAction.request.url?.scheme?.lowercased() == "https" else {
            decisionHandler(.cancel)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didStartProvisionalNavigation navigation: WKNavigation!) {
        isLoading = true
        failedToLoad = false
        updateNavigationState()
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        isLoading = false
        failedToLoad = false
        selectedCategory = webView.url.flatMap { url in MarketplaceCategory.allCases.first { $0.path == url.path } }
        updateNavigationState()
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        recordFailure(error)
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        recordFailure(error)
    }

    func webView(_ webView: WKWebView, createWebViewWith navigationAction: WKNavigationAction,
                 windowFeatures: WKWindowFeatures) -> WKWebView? {
        // Checkout and sign-in links sometimes request a new window. Keep HTTPS flows in this page.
        guard navigationAction.request.url?.scheme?.lowercased() == "https" else { return nil }
        webView.load(navigationAction.request)
        return nil
    }
}

private struct MarketplaceWebContent: NSViewRepresentable {
    let webView: WKWebView
    func makeNSView(context: Context) -> WKWebView { webView }
    func updateNSView(_ view: WKWebView, context: Context) {}
}
