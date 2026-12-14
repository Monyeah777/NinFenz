import org.jetbrains.compose.desktop.application.dsl.TargetFormat
import java.util.Properties

plugins {
    kotlin("jvm") version "2.1.20"
    kotlin("plugin.serialization") version "2.1.20"
    id("org.jetbrains.compose") version "1.7.3"
    id("org.jetbrains.kotlin.plugin.compose") version "2.1.20"
}

val productVersionProps = Properties().apply {
    rootProject.file("../version.properties").reader(Charsets.UTF_8).use { load(it) }
}
val productVersion = productVersionProps.getProperty("product.version")

kotlin {
    jvmToolchain(21)
}

dependencies {
    implementation(compose.desktop.currentOs)
    implementation(compose.material3)
    implementation("dev.ninfenz:nf-shared:0.1.0")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.8.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.9.0")
    implementation("net.java.dev.jna:jna:5.17.0")
    implementation("org.xerial:sqlite-jdbc:3.46.1.3")
    implementation("org.apache.pdfbox:pdfbox:2.0.31")
    implementation("org.jsoup:jsoup:1.17.2")
    implementation("org.apache.poi:poi-ooxml:5.2.5")
    testImplementation("junit:junit:4.13.2")
}

// 原生核心（Windows/macOS/Linux 平台库）在构建时从 app/core/target 复制进 resources；
// 找不到时不失败、不造假：UI 显示 NF-E-005 与安装指引。
val coreResourceDir = layout.buildDirectory.dir("generated/core-resources")

val osName = System.getProperty("os.name").lowercase()
val nativeName = when {
    osName.contains("mac") -> "libnf_app_core.dylib"
    osName.contains("linux") -> "libnf_app_core.so"
    else -> "nf_app_core.dll"
}
val nativeCandidates = listOf(
    "../core/target/release/$nativeName",
    "../core/target/aarch64-apple-darwin/release/$nativeName",
    "../core/target/x86_64-apple-darwin/release/$nativeName",
    "../core/target/debug/$nativeName"
).map { rootProject.projectDir.toPath().resolve(it).normalize().toFile() }

val copyCoreNative = tasks.register<Copy>("copyCoreNative") {
    val src = nativeCandidates.firstOrNull { it.exists() }
    if (src != null) {
        from(src)
    }
    // 资源路径固定为 /native/<平台库名>（CoreBridgeJna 先按此查找）
    into(coreResourceDir.map { dir -> dir.dir("native") })
    doFirst {
        if (src == null) {
            logger.warn("[nf-studio] 未找到 $nativeName（app/core/target/release 或目标三元组）：Studio 可启动，但 CoreBridge 显示 NF-E-005。修复：cd app/core && cargo build --release")
        } else {
            logger.lifecycle("[nf-studio] 打包原生核心：" + src.absolutePath)
        }
    }
}

sourceSets {
    main {
        resources.srcDir(coreResourceDir)
    }
}

tasks.named<org.gradle.language.jvm.tasks.ProcessResources>("processResources") {
    dependsOn(copyCoreNative)
    from(rootProject.file("../version.properties"))
}

tasks.withType<Test>().configureEach {
    useJUnit()
}

compose.desktop {
    application {
        mainClass = "dev.ninfenz.studio.MainKt"
        nativeDistributions {
            // Windows 侧只配置 Msi；macOS 侧只配置 Dmg（Compose 的 Dmg 版本要求 > 0）。
            if (osName.contains("mac")) targetFormats(TargetFormat.Dmg) else targetFormats(TargetFormat.Msi)
            packageName = "NFStudio"
            // 旧 Compose 桌面 macOS 参考包受 Dmg MAJOR>0 限制；新版原生 macOS 用 0.4.0。
            packageVersion = if (osName.contains("mac")) "1.0.0" else productVersion
            description = "NF Studio - local authoring control plane"
            vendor = "NinFenz"
            modules("java.desktop", "java.logging", "java.naming", "java.sql", "jdk.httpserver", "jdk.crypto.ec", "jdk.zipfs", "jdk.compiler", "java.compiler", "jdk.unsupported")
            // 文件关联（Windows 安装包注册 .nfg 双击打开；OS 级验证见 README OPEN）
            fileAssociation(
                extension = "nfg",
                description = "NF pipeline graph (nf-pipeline-graph/1)",
                mimeType = "application/json"
            )
        }
    }
}
