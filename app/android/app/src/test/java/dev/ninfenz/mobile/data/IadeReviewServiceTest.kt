package dev.ninfenz.mobile.data

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeReviewServiceTest {
    @Test
    fun importsAndSavesCandidateDecisions() {
        val root = File.createTempFile("nf-iade-review-", "").apply { delete(); mkdirs() }
        val file = File(root, "result.json").apply {
            writeText(
                """{"schema":"nf-iade-ccos-result/1","task_id":"ct_demo-1234","document_id":"doc-1","status":"succeeded","candidates":[{"block_id":"b1","kind":"evidence","text":"candidate","confidence":60}],"human_review":false}""",
                Charsets.UTF_8
            )
        }
        val service = IadeReviewService(root)
        val (review, error) = service.import(file)
        assertNull(error)
        assertNotNull(review)
        assertEquals(1, review!!.candidates.size)
        val decided = review.copy(candidates = listOf(review.candidates.single().copy(decision = "accepted")))
        assertTrue(service.save(decided))
        assertTrue(File(root, "iade/reviews/ct_demo-1234.json").isFile)
        val exported = service.export(decided)
        assertNotNull(exported)
        assertTrue(exported!!.readText(Charsets.UTF_8).contains("candidate"))
    }
}
