package com.manik.kanmani

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AiClientTest {

    @Test
    fun geminiEndpointUsesHttpsAndOfficialHost() {
        val endpoint = AiClient.buildGeminiEndpoint("gemini-2.5-flash", "test-key")
        assertTrue(endpoint.startsWith("https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"))
    }

    @Test
    fun offlineSmartGreetingUsesConfiguredUserName() {
        val client = AiClient(AssistantSettings(provider = AiProvider.OFFLINE_SMART, userName = "Mani"))
        val reply = client.generateOfflineSmartReply("hello")
        assertTrue(reply.contains("Mani"))
        assertTrue(reply.contains("Jarvis"))
    }

    @Test
    fun missingGeminiKeyExplainsRequirementClearly() {
        val client = AiClient(AssistantSettings(provider = AiProvider.GEMINI, geminiApiKey = ""))
        val reply = client.generateOfflineSmartReply("explain quantum computing", missingKeyNotice = true)
        assertTrue(reply.contains("Gemini API key", ignoreCase = true))
    }

    @Test
    fun systemPromptIdentifiesAssistantAsJarvis() {
        val prompt = AiClient.buildSystemPrompt("Mani")
        assertTrue(prompt.contains("Jarvis"))
        assertFalse(prompt.contains("Kanmani", ignoreCase = true))
        assertTrue(prompt.contains("Mani"))
    }
}
