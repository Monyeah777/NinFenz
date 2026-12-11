plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("org.jetbrains.kotlin.plugin.serialization")
    id("app.cash.paparazzi") version "2.0.0-alpha02"
}

import java.util.Properties

val productVersionProps = Properties().apply {
    rootProject.file("../version.properties").reader(Charsets.UTF_8).use { load(it) }
}
val productVersion = productVersionProps.getProperty("product.version")
val productPreview = productVersionProps.getProperty("product.preview")
val productVersionCode = productVersionProps.getProperty("product.versionCode").toInt()

val uploadStore = System.getenv("NF_UPLOAD_STORE_FILE")
val uploadStorePass = System.getenv("NF_UPLOAD_STORE_PASSWORD")
val uploadKeyAlias = System.getenv("NF_UPLOAD_KEY_ALIAS")
val uploadKeyPass = System.getenv("NF_UPLOAD_KEY_PASSWORD")
val hasUploadSigning = !uploadStore.isNullOrBlank() && !uploadStorePass.isNullOrBlank() &&
    !uploadKeyAlias.isNullOrBlank() && !uploadKeyPass.isNullOrBlank()
val abiSplit = System.getenv("NF_ABI_SPLIT") == "1"
val nfEdition = ((findProperty("nfEdition") as String?) ?: "daily").lowercase()

android {
    namespace = "dev.ninfenz.mobile"
    compileSdk = 36
    buildToolsVersion = "36.0.0"

    defaultConfig {
        applicationId = "dev.ninfenz.mobile"
        minSdk = 26
        targetSdk = 36
        versionCode = productVersionCode
        versionName = productVersion + "-" + productPreview
        buildConfigField("String", "NF_EDITION", "\"$nfEdition\"")
        buildConfigField("boolean", "NF_AI_ENABLED", "false")
        // ABI 与 Rust 交叉编译目标一致（app/scripts/build_core_android.sh）
        if (!abiSplit) {
            ndk {
                abiFilters.addAll(listOf("arm64-v8a", "x86_64"))
            }
        }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }

    signingConfigs {
        if (hasUploadSigning) {
            create("upload") {
                storeFile = file(uploadStore!!)
                storePassword = uploadStorePass
                keyAlias = uploadKeyAlias
                keyPassword = uploadKeyPass
            }
        }
    }

    dynamicFeatures += setOf(":feature:ocr")

    buildTypes {
        getByName("release") {
            if (hasUploadSigning) signingConfig = signingConfigs.getByName("upload")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
        // 性能测量变体：与 release 同源（profileable + 非 debuggable），仅用于 Macrobenchmark。
        // 2026-11-28 收口实测：测试 APK（com.android.test）拿不到自己的 R8 规则，同进程类遮蔽
        // 会随 app 侧 R8 收缩逐层出现（kotlin Intrinsics → androidx.arch/startup/tracing →
        // lifecycle 接口），无法靠被测侧 keep 规则穷举；故 benchmark 变体关闭代码/资源压缩，
        // 让两侧 APK 的运行时类保持原始形态。**生产 release 仍是全量 R8**，口径差异已记入
        // results/app/0.3.7_PERF_BASELINE.md（benchmark 变体仅用于 harness/指标采集，不作发布物）。
        // AI 接入专用变体：带 INTERNET、debug 签名、不混淆。**不出现在默认产物里**。
        create("online") {
            initWith(getByName("release"))
            signingConfig = signingConfigs.getByName("debug")
            isDebuggable = true
            isMinifyEnabled = false
            isShrinkResources = false
            // 不加 applicationIdSuffix：Robolectric 用例按固定包名解析 MainActivity，
            // 加后缀会让整套 UI 用例在 online 变体下集体失败（同一时间只装一个包，冲突可接受）。
            versionNameSuffix = "-online"
            buildConfigField("boolean", "NF_AI_ENABLED", "true")
            // 动态功能模块只有 debug/release 变体，这里显式回退，否则 :feature:ocr 解析不到。
            matchingFallbacks += listOf("release", "debug")
        }
        create("benchmark") {
            initWith(getByName("release"))
            signingConfig = signingConfigs.getByName("debug")
            matchingFallbacks += listOf("release")
            isDebuggable = false
            isMinifyEnabled = false
            isShrinkResources = false
        }
    }

    // AI 接入是**网络功能**：只在 online 变体里打开（release/debug 保持无 INTERNET 且不显示入口）。
    // 在 defaultConfig 里按 build type 注入，避免 buildTypes 之间的 defaultConfig 继承顺序问题。

    buildFeatures {
        compose = true
        buildConfig = true
    }

    // 可选 ABI split：默认 universal APK；设置 NF_ABI_SPLIT=1 时产出按 ABI 拆分的 APK
    splits {
        abi {
            isEnable = abiSplit
            reset()
            include("arm64-v8a", "x86_64")
            isUniversalApk = false
        }
    }

    // 动态语言切换：AAB 不分语言拆包，避免运行期切 locale 缺资源
    bundle {
        language {
            enableSplit = false
        }
    }

    // 16KB page：native lib 以未压缩、页对齐方式打包（AGP 8.10 起 useLegacyPackaging=false 为默认，仍显式钉住）
    packaging {
        jniLibs {
            useLegacyPackaging = false
        }
        resources {
            excludes.addAll(listOf("META-INF/AL2.0", "META-INF/LGPL2.1", "META-INF/LICENSE*", "META-INF/NOTICE*"))
            // PDFBox Android 真正使用 assets/com/tom_roush；JAR 内同路径副本重复，排除以减小包体。
            excludes.add("com/tom_roush/**")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    kotlinOptions {
        jvmTarget = "17"
    }

    lint {
        // 离线环境缺 android.tools:lint-gradle；发布前在联网 CI 单独跑 lint
        checkReleaseBuilds = false
    }

    testOptions {
        unitTests.isReturnDefaultValues = true
        // Robolectric/Compose UI 测试需要 Android 资源
        unitTests.isIncludeAndroidResources = true
    }

    // 错误码单一真源：构建时复制 app/schema/error_codes.json 为 Java resource（Settings 诊断页用）
    sourceSets {
        getByName("main") {
            resources.srcDir(layout.buildDirectory.dir("generated/schema-resources"))
        }
    }
}

// 原生核心缺席时不阻断构建（APK 仍产出），但构建日志明确提示——UI 运行时给出 NF-E-005 指引，不静默假数据。
tasks.named("preBuild") {
    doFirst {
        val arm = file("src/main/jniLibs/arm64-v8a/libnf_app_core.so").exists()
        val x86 = file("src/main/jniLibs/x86_64/libnf_app_core.so").exists()
        if (!arm || !x86) {
            logger.warn("[nf-mobile] jniLibs 缺 libnf_app_core.so（arm64-v8a=" + arm + ", x86_64=" + x86 + "）。APK 可构建；运行时 CoreBridge 报 NF-E-005。修复：bash app/scripts/build_core_android.sh")
        }
    }
}

// schema 单一真源：把 app/schema/*.json 复制进 build/generated（android.sourceSets.main.resources 已登记该目录）。
// 同时生成 index.json，供 Pro Schema Lab 枚举（Android 不能可靠列 Java 资源目录）。
val schemaRoot = rootProject.projectDir.toPath().resolve("../schema").normalize().toFile()
val copyErrorCatalog = tasks.register<Copy>("copyErrorCatalog") {
    outputs.upToDateWhen { false } // index.json 必须每次生成
    from(schemaRoot) { include("*.json") }
    into(layout.buildDirectory.dir("generated/schema-resources/schema"))
    doLast {
        val outDir = layout.buildDirectory.dir("generated/schema-resources/schema").get().asFile
        val names = (schemaRoot.listFiles { f -> f.isFile && f.name.endsWith(".json") } ?: emptyArray())
            .map { it.name }
            .sorted()
        val index = buildString {
            append("{\"schema\":\"nf-schema-index/1\",\"names\":[")
            append(names.joinToString(",") { "\"" + it + "\"" })
            append("]}")
        }
        outDir.resolve("index.json").writeText(index, Charsets.UTF_8)
    }
}
tasks.matching { it.name.startsWith("process") && it.name.endsWith("JavaRes") }.configureEach {
    dependsOn(copyErrorCatalog)
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2025.05.00"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.ui:ui-graphics")
    implementation("androidx.compose.ui:ui-tooling-preview")
    implementation("androidx.compose.ui:ui-text-google-fonts")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.8.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    // JNA aar：内含 Android ABI 的 libjnidispatch.so（Android 上 JNA 必须用 aar 变体）
    implementation("dev.ninfenz:nf-shared:0.1.0")
    implementation("net.java.dev.jna:jna:5.17.0@aar")
    implementation("com.tom-roush:pdfbox-android:2.0.27.0") {
        exclude(group = "org.bouncycastle")
    }
    implementation("androidx.profileinstaller:profileinstaller:1.4.0")
    implementation("com.google.android.play:feature-delivery:2.1.0")

    debugImplementation("androidx.compose.ui:ui-tooling")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.8.1")
    testImplementation("org.robolectric:robolectric:4.17")
    testImplementation("androidx.test:core:1.6.1")
    testImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    testImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}
