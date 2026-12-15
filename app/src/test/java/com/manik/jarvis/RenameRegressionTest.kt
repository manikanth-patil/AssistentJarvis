package com.manik.jarvis

import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class RenameRegressionTest {

    private fun resolveSrcDir(): File {
        val candidates = listOf(
            File("src"),
            File("app/src")
        )
        return candidates.firstOrNull { it.exists() && it.isDirectory }
            ?: error("Could not locate src directory from working directory ${File(".").absolutePath}")
    }

    @Test
    fun noLegacyNameRemainsInSrcExceptPackageRefactorLines() {
        val srcDir = resolveSrcDir()
        val files = srcDir.walkTopDown()
            .filter { it.isFile && it.extension in setOf("kt", "xml", "kts", "java") }
            .toList()

        assertTrue("Expected source/resource files under ${srcDir.path}", files.isNotEmpty())

        val violations = mutableListOf<String>()
        for (file in files) {
            file.readLines().forEachIndexed { index, rawLine ->
                if (!rawLine.contains("kanmani", ignoreCase = true)) return@forEachIndexed

                val line = rawLine.trim()
                val allowed = line.contains("package com.manik.kanmani") ||
                    line.contains("import com.manik.kanmani") ||
                    line.contains("com.manik.kanmani")

                if (!allowed) {
                    violations.add("${file.path}:${index + 1}: $line")
                }
            }
        }

        assertTrue(
            "Found unexpected legacy name references:\n${violations.joinToString("\n")}",
            violations.isEmpty()
        )
    }
}
