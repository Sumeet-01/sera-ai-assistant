// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "DonnaCompanion",
    platforms: [.macOS(.v13)],
    targets: [
        .executableTarget(
            name: "DonnaCompanion",
            linkerSettings: [
                .linkedFramework("AppKit"),
                .linkedFramework("AVFoundation"),
                .linkedFramework("ApplicationServices"),
            ]
        )
    ]
)
