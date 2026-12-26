// swift-tools-version: 6.0
// DragonDive native macOS companion app (clean-room Swift Package).
import Foundation
import PackageDescription

let swift5Mode: [SwiftSetting] = [.swiftLanguageMode(.v5)]

let cltFrameworks = "/Library/Developer/CommandLineTools/Library/Developer/Frameworks"
let cltUsrLib = "/Library/Developer/CommandLineTools/Library/Developer/usr/lib"
let hasCLTTesting = FileManager.default.fileExists(atPath: cltFrameworks + "/Testing.framework")

let testSwiftSettings: [SwiftSetting] = swift5Mode + (
    hasCLTTesting
        ? [.unsafeFlags(["-F", cltFrameworks, "-Xfrontend", "-disable-cross-import-overlays"])]
        : []
)
let testLinkerSettings: [LinkerSetting] = hasCLTTesting
    ? [.unsafeFlags([
        "-F", cltFrameworks,
        "-Xlinker", "-rpath", "-Xlinker", cltFrameworks,
        "-Xlinker", "-rpath", "-Xlinker", cltUsrLib,
    ])]
    : []

let package = Package(
    name: "DragonDive",
    platforms: [.macOS(.v13)],
    products: [
        .library(name: "DragonDiveKit", targets: ["DragonDiveKit"]),
        .executable(name: "DragonDiveApp", targets: ["DragonDiveApp"]),
    ],
    targets: [
        .target(
            name: "DragonDiveKit",
            swiftSettings: swift5Mode,
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("ApplicationServices"),
                .linkedFramework("AVFoundation"),
                .linkedFramework("Carbon"),
                .linkedFramework("CoreMedia"),
                .linkedFramework("CoreText"),
                .linkedFramework("CoreVideo"),
                .linkedFramework("Metal"),
                .linkedFramework("MetalKit"),
                .linkedFramework("NaturalLanguage"),
                .linkedFramework("QuartzCore"),
                .linkedFramework("ScreenCaptureKit"),
            ]
        ),
        .executableTarget(
            name: "DragonDiveApp",
            dependencies: ["DragonDiveKit"],
            swiftSettings: swift5Mode,
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("Carbon"),
                .linkedFramework("Security"),
            ]
        ),
        .testTarget(
            name: "DragonDiveTests",
            dependencies: ["DragonDiveKit"],
            swiftSettings: testSwiftSettings,
            linkerSettings: testLinkerSettings
        ),
    ]
)
