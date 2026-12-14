import asyncio
import json
import traceback
import time
import websockets

def _normalize_schema(node):
    """Recursively lowercase Gemini's uppercase type names into JSON Schema form.

    Gemini tool declarations use OBJECT/STRING/INTEGER/ARRAY; the OpenAI-style
    schema Deepgram expects requires lowercase. Only the top level was converted
    before, so nested properties kept arriving as {"type": "STRING"} and broke
    function calling for every tool that takes arguments.
    """
    if isinstance(node, list):
        return [_normalize_schema(item) for item in node]
    if not isinstance(node, dict):
        return node

    out = {}
    for key, value in node.items():
        if key == "type" and isinstance(value, str):
            out[key] = value.lower()
        else:
            out[key] = _normalize_schema(value)
    return out


def build_deepgram_functions(ruvi_tools):
    deepgram_functions = []
    for tool in ruvi_tools:
        params = tool.get("parameters") or {"type": "object", "properties": {}}
        params_dict = _normalize_schema(params)
        # A function with no declared properties still needs a valid object schema.
        params_dict.setdefault("type", "object")
        params_dict.setdefault("properties", {})
        deepgram_functions.append({
            "name": tool["name"],
            "description": tool.get("description", ""),
            "parameters": params_dict
        })
    return deepgram_functions

class DeepgramVoiceAgent:
    # Voice Agent v1. The pre-v1 endpoint ("wss://agent.deepgram.com/agent" with a
    # "SettingsConfiguration" message) is retired and silently fails to configure.
    AGENT_URL = "wss://agent.deepgram.com/v1/agent/converse"

    def __init__(self, api_key: str, ruvi_live, send_sample_rate=16000, recv_sample_rate=24000,
                 listen_model="nova-3", think_model="gpt-4o-mini", speak_model="aura-2-thalia-en"):
        self.api_key = api_key
        self.ruvi = ruvi_live
        self.ws = None
        self._loop = None
        self.send_sample_rate = send_sample_rate
        self.recv_sample_rate = recv_sample_rate
        self.listen_model = listen_model
        self.think_model = think_model
        self.speak_model = speak_model
        self._task = None

    def _build_settings(self, system_prompt: str, tools: list) -> dict:
        return {
            "type": "Settings",
            "audio": {
                "input": {
                    "encoding": "linear16",
                    "sample_rate": self.send_sample_rate
                },
                "output": {
                    "encoding": "linear16",
                    "sample_rate": self.recv_sample_rate,
                    "container": "none"
                }
            },
            "agent": {
                "language": "en",
                "listen": {
                    "provider": {"type": "deepgram", "model": self.listen_model}
                },
                "think": {
                    # v1 moves the model inside provider and renames
                    # "instructions" to "prompt".
                    "provider": {"type": "open_ai", "model": self.think_model},
                    "prompt": system_prompt,
                    "functions": build_deepgram_functions(tools)
                },
                "speak": {
                    "provider": {"type": "deepgram", "model": self.speak_model}
                }
            }
        }

    async def connect(self, system_prompt: str, tools: list):
        if not self.api_key:
            raise ValueError("Deepgram API Key not set.")

        self._loop = asyncio.get_event_loop()
        headers = {"Authorization": f"Token {self.api_key}"}

        self.ws = await websockets.connect(self.AGENT_URL, additional_headers=headers)
        await self.ws.send(json.dumps(self._build_settings(system_prompt, tools)))
        print("[DEEPGRAM] WebSocket connected & configured.")

    async def send_audio(self, audio_data: bytes):
        if self.ws:
            try:
                await self.ws.send(audio_data)
            except Exception:
                pass

    class _MockFC:
        """Shaped like a Gemini FunctionCall so RuviLive._execute_tool can consume it."""
        def __init__(self, c_id, n, a):
            self.id = c_id
            self.name = n
            self.args = a

    @staticmethod
    def _parse_function_calls(data: dict) -> list:
        """Pull out (id, name, args) triples from a FunctionCallRequest.

        v1 batches calls under "functions" with keys id/name/arguments; the older
        payload was flat (function_call_id/function_name/function_args). Accept
        both so a schema change on their side doesn't silently drop tool calls.
        """
        raw_calls = data.get("functions")
        if not isinstance(raw_calls, list):
            raw_calls = [{
                "id": data.get("function_call_id"),
                "name": data.get("function_name"),
                "arguments": data.get("function_args", "{}"),
            }]

        calls = []
        for call in raw_calls:
            if not isinstance(call, dict):
                continue
            name = call.get("name") or call.get("function_name")
            if not name:
                continue
            args_raw = call.get("arguments")
            if args_raw is None:
                args_raw = call.get("function_args", "{}")
            if isinstance(args_raw, dict):
                args = args_raw
            else:
                try:
                    args = json.loads(args_raw or "{}")
                except Exception:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
            calls.append((call.get("id") or call.get("function_call_id"), name, args))
        return calls

    async def _handle_function_call(self, data: dict):
        for call_id, name, args in self._parse_function_calls(data):
            print(f"[DEEPGRAM] 📞 Function call: {name}")
            try:
                response = await self.ruvi._execute_tool(self._MockFC(call_id, name, args))
                result_data = response.response.get("result", "Done.")
            except Exception as e:
                # Never leave the agent waiting on a response it will never get.
                print(f"[DEEPGRAM] ⚠️ Tool {name} failed: {e}")
                traceback.print_exc()
                result_data = f"Tool {name} failed: {e}"

            print(f"[DEEPGRAM] 📤 Tool {name} result: {str(result_data)[:50]}")
            output = str(result_data)[:2000]  # clamp length just in case
            if not self.ws:
                return
            await self.ws.send(json.dumps({
                "type": "FunctionCallResponse",
                "id": call_id,
                "name": name,
                "content": output,
            }))

    async def _dispatch(self, data: dict):
        msg_type = data.get("type", "")

        if msg_type == "FunctionCallRequest":
            await self._handle_function_call(data)

        elif msg_type == "AgentStartedSpeaking":
            self.ruvi.set_speaking(True)

        # v1 signals the end of agent audio with AgentAudioDone; the older name
        # was AgentFinishedSpeaking. Missing this leaves the UI stuck speaking.
        elif msg_type in ("AgentAudioDone", "AgentFinishedSpeaking"):
            self.ruvi.set_speaking(False)

        elif msg_type == "UserStartedSpeaking":
            # Stop current text-to-speech from playing
            from actions.attention_monitor import stop_native_speech
            try:
                stop_native_speech()
            except Exception:
                pass

        elif msg_type in ("Welcome", "SettingsApplied"):
            print(f"[DEEPGRAM] ✅ {msg_type}")

        elif msg_type in ("Error", "Warning"):
            # Previously swallowed as a "JSON Error", which hid the one message
            # that explains why a connection or config was rejected.
            print(f"[DEEPGRAM] ❌ {msg_type}: {json.dumps(data)[:500]}")

    async def receive_loop(self):
        try:
            async for message in self.ws:
                if isinstance(message, bytes):
                    # Route audio output from agent to the audio player Queue
                    if self.ruvi.audio_in_queue is not None:
                        self.ruvi.audio_in_queue.put_nowait(message)
                    continue

                try:
                    data = json.loads(message)
                except Exception as e:
                    print(f"[DEEPGRAM] JSON Error: {e}")
                    continue

                try:
                    await self._dispatch(data)
                except websockets.ConnectionClosed:
                    raise
                except Exception as e:
                    print(f"[DEEPGRAM] Handler error on {data.get('type')}: {e}")
                    traceback.print_exc()
        except websockets.ConnectionClosed:
            print("[DEEPGRAM] Connection closed by server.")
        except Exception as e:
            print(f"[DEEPGRAM] Receive error: {e}")
            traceback.print_exc()
        finally:
            # Crucial: set ws to None so main's loop breaks and tasks know to terminate
            self.ws = None

    async def close(self):
        if self.ws:
            await self.ws.close()
            self.ws = None
            print("[DEEPGRAM] Disconnected.")
