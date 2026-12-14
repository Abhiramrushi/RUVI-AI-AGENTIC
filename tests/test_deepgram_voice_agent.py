import pytest
import json
from actions.deepgram_voice_agent import build_deepgram_functions

class MockRuvi:
    def __init__(self):
        self.audio_in_queue = []
        self.is_speaking = False
        
    def set_speaking(self, val):
        self.is_speaking = val
        
    async def _execute_tool(self, fc):
        class MockConfig:
            def __init__(self):
                 self.response = {"result": "Success"}
        return MockConfig()

def test_tool_schema_conversion():
    # Mock Gemini Tool Declarations format
    gemini_tools = [
        {
            "name": "weather_report",
            "description": "Gives the weather report to user",
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "city": {"type": "STRING", "description": "City name"}
                },
                "required": ["city"]
            }
        },
        {
            "name": "open_app",
            "description": "Open an application",
            # missing parameters should map to empty object per build_deepgram_functions
        }
    ]

    # 1. Convert to Deepgram (OpenAI) schema
    dg_tools = build_deepgram_functions(gemini_tools)

    assert len(dg_tools) == 2
    assert dg_tools[0]["name"] == "weather_report"
    # Ensure uppercase OBJECT was converted to lowercase object
    assert dg_tools[0]["parameters"]["type"] == "object"
    # Nested property types must be lowercased too, not just the top level
    assert dg_tools[0]["parameters"]["properties"]["city"]["type"] == "string"
    # Non-type values must be left untouched
    assert dg_tools[0]["parameters"]["properties"]["city"]["description"] == "City name"
    assert dg_tools[0]["parameters"]["required"] == ["city"]
    assert dg_tools[1]["name"] == "open_app"
    assert dg_tools[1]["parameters"]["type"] == "object"
    assert dg_tools[1]["parameters"]["properties"] == {}


def test_deeply_nested_schema_conversion():
    gemini_tools = [
        {
            "name": "send_payload",
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "items": {
                        "type": "ARRAY",
                        "items": {
                            "type": "OBJECT",
                            "properties": {
                                "qty": {"type": "INTEGER"},
                                "label": {"type": "STRING"},
                            },
                        },
                    }
                },
            },
        }
    ]

    params = build_deepgram_functions(gemini_tools)[0]["parameters"]

    items = params["properties"]["items"]
    assert items["type"] == "array"
    assert items["items"]["type"] == "object"
    assert items["items"]["properties"]["qty"]["type"] == "integer"
    assert items["items"]["properties"]["label"]["type"] == "string"


def test_conversion_does_not_mutate_input():
    """TOOL_DECLARATIONS is module-level and reused across reconnects."""
    original = {
        "name": "weather_report",
        "parameters": {
            "type": "OBJECT",
            "properties": {"city": {"type": "STRING"}},
        },
    }

    build_deepgram_functions([original])

    assert original["parameters"]["type"] == "OBJECT"
    assert original["parameters"]["properties"]["city"]["type"] == "STRING"

@pytest.mark.asyncio
async def test_module_can_be_imported():
    from actions.deepgram_voice_agent import DeepgramVoiceAgent
    agent = DeepgramVoiceAgent("fake_key", MockRuvi())
    assert agent.api_key == "fake_key"


def test_parse_function_calls_v1_batch():
    from actions.deepgram_voice_agent import DeepgramVoiceAgent

    data = {
        "type": "FunctionCallRequest",
        "functions": [
            {"id": "c1", "name": "weather_report",
             "arguments": '{"city": "Hyderabad"}', "client_side": True},
            {"id": "c2", "name": "open_app", "arguments": "{}"},
        ],
    }

    calls = DeepgramVoiceAgent._parse_function_calls(data)

    assert calls == [
        ("c1", "weather_report", {"city": "Hyderabad"}),
        ("c2", "open_app", {}),
    ]


def test_parse_function_calls_legacy_flat():
    from actions.deepgram_voice_agent import DeepgramVoiceAgent

    data = {
        "type": "FunctionCallRequest",
        "function_call_id": "c9",
        "function_name": "open_app",
        "function_args": '{"app_name": "notepad"}',
    }

    assert DeepgramVoiceAgent._parse_function_calls(data) == [
        ("c9", "open_app", {"app_name": "notepad"})
    ]


def test_parse_function_calls_tolerates_bad_arguments():
    from actions.deepgram_voice_agent import DeepgramVoiceAgent

    # Malformed JSON, already-decoded dict, and a nameless entry.
    data = {
        "functions": [
            {"id": "a", "name": "t1", "arguments": "not json"},
            {"id": "b", "name": "t2", "arguments": {"x": 1}},
            {"id": "c", "arguments": "{}"},
        ]
    }

    assert DeepgramVoiceAgent._parse_function_calls(data) == [
        ("a", "t1", {}),
        ("b", "t2", {"x": 1}),
    ]


def test_settings_payload_uses_v1_schema():
    from actions.deepgram_voice_agent import DeepgramVoiceAgent

    agent = DeepgramVoiceAgent("fake_key", MockRuvi())
    settings = agent._build_settings("be helpful", [
        {"name": "weather_report", "parameters": {
            "type": "OBJECT", "properties": {"city": {"type": "STRING"}}}},
    ])

    assert settings["type"] == "Settings"
    assert "v1/agent/converse" in DeepgramVoiceAgent.AGENT_URL

    think = settings["agent"]["think"]
    # v1 nests the model inside provider and renames instructions -> prompt.
    assert think["provider"]["model"] == "gpt-4o-mini"
    assert think["prompt"] == "be helpful"
    assert "instructions" not in think
    assert think["functions"][0]["parameters"]["properties"]["city"]["type"] == "string"

    assert settings["agent"]["listen"]["provider"]["type"] == "deepgram"
    assert settings["agent"]["speak"]["provider"]["type"] == "deepgram"


@pytest.mark.asyncio
async def test_function_call_response_is_sent_even_when_tool_raises():
    from actions.deepgram_voice_agent import DeepgramVoiceAgent

    sent = []

    class FailingRuvi(MockRuvi):
        async def _execute_tool(self, fc):
            raise RuntimeError("boom")

    class FakeWS:
        async def send(self, payload):
            sent.append(json.loads(payload))

    agent = DeepgramVoiceAgent("fake_key", FailingRuvi())
    agent.ws = FakeWS()

    await agent._handle_function_call({
        "functions": [{"id": "c1", "name": "weather_report", "arguments": "{}"}]
    })

    assert len(sent) == 1
    assert sent[0]["type"] == "FunctionCallResponse"
    assert sent[0]["id"] == "c1"
    assert sent[0]["name"] == "weather_report"
    assert "boom" in sent[0]["content"]


@pytest.mark.asyncio
async def test_agent_audio_done_clears_speaking_state():
    from actions.deepgram_voice_agent import DeepgramVoiceAgent

    ruvi = MockRuvi()
    agent = DeepgramVoiceAgent("fake_key", ruvi)

    await agent._dispatch({"type": "AgentStartedSpeaking"})
    assert ruvi.is_speaking is True

    await agent._dispatch({"type": "AgentAudioDone"})
    assert ruvi.is_speaking is False
