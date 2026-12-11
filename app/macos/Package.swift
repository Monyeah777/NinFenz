// swift-tools-version: 5.10
import PackageDescription

let package = Package(
    name: "NFStudio",
    platforms: [.macOS(.v14)],
    products: [
        .library(name: "NFStudioCore", targets: ["NFStudioCore"]),
        .executable(name: "NFStudioApp", targets: ["NFStudioApp"])
    ],
    targets: [
        .target(name: "NFStudioCore"),
        .executableTarget(name: "NFStudioApp", dependencies: ["NFStudioCore"]),
        .testTarget(name: "NFStudioCoreTests", dependencies: ["NFStudioCore"])
    ]
)
