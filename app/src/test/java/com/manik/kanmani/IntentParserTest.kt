package com.manik.kanmani

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IntentParserTest {

    @Test
    fun parseRequiredOfflineCommandsWithPunctuation() {
        assertEquals(ParsedIntent.GetDate, IntentParser.parse("What is today's date?"))
        assertEquals(ParsedIntent.GetDate, IntentParser.parse("What day is it?"))
        assertEquals(ParsedIntent.GetTime, IntentParser.parse("What time is it?"))
        assertEquals(ParsedIntent.OpenApp("WhatsApp"), IntentParser.parse("Open WhatsApp."))
        assertEquals(ParsedIntent.OpenApp("YouTube"), IntentParser.parse("Open YouTube."))
        assertEquals(ParsedIntent.OpenApp("Camera"), IntentParser.parse("Open Camera."))
        assertEquals(ParsedIntent.OpenSettings(SettingsTarget.GENERAL), IntentParser.parse("Open Settings."))
        assertEquals(ParsedIntent.OpenSettings(SettingsTarget.WIFI), IntentParser.parse("Open Wi-Fi settings."))
        assertEquals(ParsedIntent.CheckBattery, IntentParser.parse("Check battery."))
        assertEquals(ParsedIntent.ToggleFlashlight(true), IntentParser.parse("Turn flashlight on."))
        assertEquals(ParsedIntent.ToggleFlashlight(false), IntentParser.parse("Turn flashlight off."))
        assertEquals(ParsedIntent.Help, IntentParser.parse("Help."))
    }

    @Test
    fun parseCallDoesNotTriggerOnConversation() {
        assertEquals(ParsedIntent.None, IntentParser.parse("what do you call a baby cat"))
        assertEquals(ParsedIntent.CallPhone("9876543210"), IntentParser.parse("call 9876543210"))
        assertEquals(ParsedIntent.CallPhone("Mom"), IntentParser.parse("please dial Mom"))
    }

    @Test
    fun parseAlarmAndTimerDurations() {
        assertEquals(ParsedIntent.SetAlarm(6, 30, "Jarvis Alarm"), IntentParser.parse("set alarm for 6:30 am"))
        assertEquals(ParsedIntent.SetAlarm(19, 0, "Jarvis Alarm"), IntentParser.parse("wake me up at 7 pm"))
        assertEquals(ParsedIntent.SetTimer(300, "Jarvis Timer"), IntentParser.parse("set timer for 5 minutes"))
    }

    @Test
    fun parseBasicCalculations() {
        val direct = IntentParser.parse("25 * 4")
        assertTrue(direct is ParsedIntent.Calculate)
        assertEquals("100", (direct as ParsedIntent.Calculate).formattedResult)

        val phrased = IntentParser.parse("calculate (12 + 8) * 3?")
        assertTrue(phrased is ParsedIntent.Calculate)
        assertEquals("60", (phrased as ParsedIntent.Calculate).formattedResult)
    }
}
