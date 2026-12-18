"""Tests for deterministic desktop, memory, developer, and browser intent parsing."""

from core.intent_parser import IntentParser, strip_wake_prefix


def test_strip_wake_prefix():
    assert strip_wake_prefix("Jarvis, open Chrome") == "open Chrome"
    assert strip_wake_prefix("Hey Jarvis check my battery") == "check my battery"


def test_app_and_project_intents():
    parser = IntentParser()

    chrome = parser.parse("Jarvis, open Chrome.")
    assert chrome.kind == "tool"
    assert chrome.tool_name == "open_application"
    assert chrome.args["app_name"] == "Chrome"

    vscode = parser.parse("Jarvis, open my student management project in VS Code")
    assert vscode.kind == "tool"
    assert vscode.tool_name == "open_project_vscode"
    assert "student management" in vscode.args["project_name"].lower()


def test_folder_battery_search_and_memory_intents():
    parser = IntentParser()

    folder = parser.parse("Jarvis, create a folder called AI Projects on my desktop.")
    assert folder.kind == "tool"
    assert folder.tool_name == "create_folder"
    assert folder.args["path"] == "AI Projects"
    assert folder.args["parent"].lower() == "desktop"

    battery = parser.parse("Jarvis, check my laptop battery.")
    assert battery.kind == "tool"
    assert battery.tool_name == "check_battery"

    search = parser.parse("Jarvis, search for the latest AI news.")
    assert search.kind == "tool"
    assert search.tool_name == "search_web"
    assert search.args["query"] == "the latest AI news."

    remember = parser.parse("Jarvis, remember that my current project is Jarvis Desktop.")
    assert remember.kind == "tool"
    assert remember.tool_name == "remember_fact"
    assert remember.args["key"] == "current project"
    assert remember.args["value"] == "Jarvis Desktop"

    yesterday = parser.parse("Jarvis, what did we discuss yesterday?")
    assert yesterday.kind == "tool"
    assert yesterday.tool_name == "recall_memory"
    assert yesterday.args["scope"] == "yesterday"


def test_gratitude_and_general_ai_fallback():
    parser = IntentParser()

    thanks = parser.parse("Thank you, Jarvis.")
    assert thanks.kind == "direct_reply"
    assert thanks.direct_reply == "You're welcome, sir."

    question = parser.parse("What is machine learning?")
    assert question.kind == "ai_chat"


def test_gratitude_variants():
    parser = IntentParser()
    for phrase in ("thank you", "thanks", "Jarvis thank you", "thanks Jarvis", "Thank you, Jarvis."):
        res = parser.parse(phrase)
        assert res.kind == "direct_reply"
        assert res.direct_reply == "You're welcome, sir."
