package dev.ninfenz.mobile

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import androidx.test.ext.junit.runners.AndroidJUnit4
import dev.ninfenz.mobile.core.Core
import dev.ninfenz.mobile.data.AppPrefs
import dev.ninfenz.mobile.data.AuthorArtifactsLoader
import dev.ninfenz.mobile.data.PackStore
import dev.ninfenz.mobile.data.SampleSeeder
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/**
 * 真机上的「交付链」API 测试：不点 UI，直接走应用自己的核心桥（JNI → nf-app-core）。
 *
 * 覆盖：按项目绑定的 spec 路径取件（多规格回归）→ graph-compile → assemble → validate L1 → export md。
 * 这是设备侧可脚本化的最小 API 面：`am instrument` 即可复跑，不依赖界面文本与坐标。
 */
@RunWith(AndroidJUnit4::class)
class DeliveryPipelineAndroidTest {

    private val ctx: Context get() = ApplicationProvider.getApplicationContext()

    private fun pack(): dev.ninfenz.mobile.data.PackEntry = runBlocking {
        SampleSeeder(ctx, ctx.filesDir, AppPrefs(ctx)).seed()
        val snapshot = PackStore(ctx.filesDir).scan()
        snapshot.packs.firstOrNull { it.id == "creator-pack" }
            ?: error("creator-pack 未安装：${snapshot.errors.joinToString(";")}")
    }

    @Test
    fun qaSpecAssembleValidateExport() = runBlocking {
        val pack = pack()
        // 1) 多规格取件：项目绑定问答规格时必须拿到 spec-qa（而不是 main/长文）
        val art = AuthorArtifactsLoader.load(pack, null, "pack/spec/qa.nfspec.json")
        assertEquals("spec-qa", art.spec.id)

        val compiled = Core.bridge.call(
            "graph-compile",
            buildJsonObject {
                put("graph", art.graphJson)
                put("spec", art.specJson)
            }
        )
        assertTrue(compiled.error?.message ?: "", compiled.ok)
        val plan = compiled.resultObject()!!

        val slots = buildJsonObject {
            put("SLT-01", "DeviceAPISlotOneTest20261130WithMultipleWordsToCheckInputPathWorks_")
            put("SLT-02", "要点一：同一份规范在设备端编译一次，装配与校验都走核心同一实现，结果可复算，换设备重跑摘要一致，便于交接。\n要点二：槽位约束由规范声明，长度、结构与必填项不合规会在校验阶段直接报出，不靠人肉检查，也不依赖某个模型的脾气。\n要点三：导出件带 digest 与门槛结果，交付时可证明这一版就是这一版，便于甲方复核与归档留痕，减少扯皮。\n要点四：全流程离线，应用无网络权限，素材不出本机，适合出版、律所、医疗与内网内容团队，合规上更容易过。\n要点五：模型只是变量，规范是常量；换模型不换产线，提示词与交付形态保持一致，团队不用重新学习流程。\n要点六：同一套图与槽位可批量跑多个项目，批量装配与统一门禁把返工成本压到最低，产能随复用率上升。\n要点七：产物与运行记录同源，回执、门禁结果和导出件互相对得上，出了问题能定位到具体步骤而不是整篇重写。")
            put("SLT-03", "反例：如果直接把模型输出粘进正文，没有经过槽位约束与门禁，长度与结构都会漂移，后续版本无法对比。")
            put("SLT-04", "收尾：交付前对照门禁清单过一遍，缺项补齐再导出，保证这一版可复跑、可复核、可交接，避免下游返工。")
        }
        val assembled = Core.bridge.call(
            "assemble",
            buildJsonObject {
                put("plan", plan)
                put("spec", art.specJson)
                put("inputs", slots)
            }
        )
        assertTrue(assembled.error?.message ?: "", assembled.ok)
        val markdown = assembled.resultObject()!!["markdown"]?.jsonPrimitive?.content.orEmpty()
        assertTrue("装配结果为空", markdown.isNotEmpty())

        val validated = Core.bridge.call(
            "validate",
            buildJsonObject {
                put("markdown", markdown)
                put("spec", art.specJson)
                put("plan", plan)
                put("level", "L1")
            }
        )
        assertTrue(validated.error?.message ?: "", validated.ok)
        assertEquals("pass", validated.resultObject()!!["verdict"]?.jsonPrimitive?.content)

        val outDir = File(ctx.cacheDir, "api-accept").apply { mkdirs() }
        val exported = Core.bridge.call(
            "export",
            buildJsonObject {
                put("markdown", markdown)
                put("format", "md")
                put("out_dir", outDir.absolutePath)
                put("manifest", true)
            }
        )
        assertTrue(exported.error?.message ?: "", exported.ok)
        assertTrue("导出目录里没有 md", outDir.listFiles()?.any { it.name.endsWith(".md") } == true)
    }
}
