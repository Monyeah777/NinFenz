import Foundation

public struct PrintLayout {
    public let pageWidthMm: Double
    public let marginMm: Double
    public let screenWidthDips: Double

    public init(pageWidthMm: Double = 210, marginMm: Double = 20, screenWidthDips: Double = 800) {
        self.pageWidthMm = pageWidthMm
        self.marginMm = marginMm
        self.screenWidthDips = screenWidthDips
    }

    public var contentWidthMm: Double { pageWidthMm - 2 * marginMm }
    public var contentWidthDips: Double { contentWidthMm / 25.4 * 96 }
    public var fitScale: Double { min(1, screenWidthDips / max(1, contentWidthDips)) }
}
