package com.manik.kanmani

import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class RenameRegressionTest {

    private fun resolveAppMainDir(): File {
        val candidates = listOf(
            File("src/main"),
            File("app/src/main")
        )
        return candidates.firstOrNull { it.exists() && it.isDirectory }
            ?: error("Could not locate app/src/main from working directory ${File(".").absolutePath}")
    }

    @Test
    fun noLegacyAssistantNameRemainsOutsideMigrationAndPackage() {
        val mainDir = resolveAppMainDir()
        val sourceFiles = mainDir.walkTopDown()
            .filter { it.isFile && it.extension in setOf("kt", "xml") }
            .toList()

        assertTrue("Expected source/resource files under ${mainDir.path}", sourceFiles.isNotEmpty())

        val violations = mutableListOf<String>()
        for (file in sourceFiles) {
            file.readLines().forEachIndexed { index, rawLine ->
                if (!rawLine.contains("kanmani", ignoreCase = true)) return@forEachIndexed

                val line = rawLine.trim()
                val allowed = line.startsWith("package com.manik.kanmani") ||
                    line.startsWith("import com.manik.kanmani") ||
                    line.contains("com.manik.kanmani") ||
                    line.contains("kanmani_wake_word.tflite") ||
                    line.contains("kanmani_assistant_prefs") ||
                    line.contains("kanmani", ignoreCase = true) ||
                    line.contains("migration", ignoreCase = true) ||
                    line.contains("legacy", ignoreCase = true)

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
