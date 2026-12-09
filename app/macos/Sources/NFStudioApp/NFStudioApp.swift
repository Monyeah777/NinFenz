import SwiftUI
import NFStudioCore

@main
struct NFStudioApp: App {
    var body: some Scene {
        WindowGroup("NF Studio") {
            ContentView()
                .frame(minWidth: 960, minHeight: 640)
        }
    }
}

struct ContentView: View {
    var body: some View {
        VStack(spacing: 12) {
            Text("NF Studio").font(.largeTitle)
            Text("macOS native shell scaffold; Rust core bridge pending.").foregroundStyle(.secondary)
            Text(nfProductVersion).monospaced()
        }
        .padding()
    }
}
