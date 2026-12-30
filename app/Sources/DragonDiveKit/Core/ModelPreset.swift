import Foundation
import CryptoKit

/// One-click vision configurations. Only an exact endpoint may reuse a saved key.
public struct ModelPreset: Identifiable, Equatable {
    public let id: String
    public let title: String
    public let url: String
    public let model: String
    public let dialect: String
    public let domestic: Bool

    private init(_ id: String, _ title: String, _ url: String, _ model: String,
                 domestic: Bool, dialect: String = "openai") {
        self.id = id
        self.title = title
        self.url = url
        self.model = model
        self.domestic = domestic
        self.dialect = dialect
    }

    public static let deepSeek = ModelPreset("deepseek", "DeepSeek Flash", "https://api.deepseek.com/v1",
                                             "deepseek-flash", domestic: true, dialect: "deepseek")
    public static let presets: [ModelPreset] = [
        deepSeek,
        .init("qwen", "通义千问 · Qwen3 VL Plus（北京）", "https://dashscope.aliyuncs.com/compatible-mode/v1",
              "qwen3-vl-plus", domestic: true),
        .init("kimi", "月之暗面 · Kimi K2.6", "https://api.moonshot.cn/v1", "kimi-k2.6", domestic: true),
        .init("glm", "智谱 · GLM-4.6V", "https://open.bigmodel.cn/api/paas/v4", "glm-4.6v", domestic: true),
        .init("openai", "OpenAI · GPT-5.4 mini", "https://api.openai.com/v1", "gpt-5.4-mini", domestic: false),
        .init("gemini", "Google · Gemini 3.1 Flash-Lite", "https://generativelanguage.googleapis.com/v1beta/openai",
              "gemini-3.1-flash-lite", domestic: false),
        .init("claude", "Anthropic · Claude Sonnet 4.6", "https://api.anthropic.com/v1",
              "claude-sonnet-4-6", domestic: false)
    ]

    private static func canonical(_ url: String) -> String {
        var value = url.trimmingCharacters(in: .whitespacesAndNewlines)
        while value.hasSuffix("/") { value.removeLast() }
        return value == "https://api.deepseek.com" ? deepSeek.url : value
    }

    public static func match(url: String, model: String, dialect: String) -> ModelPreset? {
        guard !["openai_realtime", "gemini_live"].contains(dialect) else { return nil }
        return presets.first { $0.url == canonical(url) && $0.model == model }
    }

    public static func account(url: String, dialect: String) -> String {
        let endpoint = canonical(url)
        let realtime = ["openai_realtime", "gemini_live"].contains(dialect)
        if !realtime, let preset = presets.first(where: { $0.url == endpoint }) {
            return "model_key." + preset.id
        }
        let scope = (realtime ? dialect : "http") + "|" + endpoint
        return "model_key." + SHA256.hash(data: Data(scope.utf8)).map { String(format: "%02x", $0) }.joined()
    }
}
