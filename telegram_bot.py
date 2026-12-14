from __future__ import annotations

import asyncio
import json
import logging
import threading
from pathlib import Path
from typing import Callable, Optional

from google import genai

from or_client import client as openrouter_client


logger = logging.getLogger("ruvi echo.telegram")
# httpx logs every request URL at INFO, and the Telegram Bot API embeds the
# bot token directly in the URL path — silence it so the token never lands
# in stdout/log files.
logging.getLogger("httpx").setLevel(logging.WARNING)


def _base_dir() -> Path:
    return Path(__file__).resolve().parent


BASE_DIR = _base_dir()
API_KEYS_FILE = BASE_DIR / "config" / "api_keys.json"


def _load_api_keys() -> dict:
    try:
        data = json.loads(API_KEYS_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def _extract_gemini_text(response) -> str:
    text_parts: list[str] = []
    try:
        for candidate in getattr(response, "candidates", []) or []:
            content = getattr(candidate, "content", None)
            if not content:
                continue
            for part in getattr(content, "parts", []) or []:
                part_text = getattr(part, "text", None)
                if part_text:
                    text_parts.append(part_text)
    except Exception:
        pass

    text = "".join(text_parts).strip()
    if text:
        return text

    try:
        return (getattr(response, "text", "") or "").strip()
    except Exception:
        return ""


def _looks_like_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(token in msg for token in ("429", "quota", "rate limit", "resource_exhausted"))


class TelegramBotService:
    def __init__(
        self,
        *,
        status_callback: Optional[Callable[[str], None]] = None,
        log_callback: Optional[Callable[[str], None]] = None,
    ):
        self._status_callback = status_callback or (lambda *_: None)
        self._log_callback = log_callback or (lambda *_: None)
        self._token = ""
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._app = None
        self._lock = threading.Lock()
        self._stopping = False
        self._app_submitter: Optional[Callable[[str, str], None]] = None
        self._active_chat_id: int | None = None
        self._target_chat_id: int | None = None

    def bind_app_submitter(self, submitter: Callable[[str, str], None]):
        self._app_submitter = submitter

    def set_target_chat_id(self, chat_id: str | int | None):
        try:
            cid = int(str(chat_id).strip())
            self._target_chat_id = cid
        except Exception:
            self._target_chat_id = None

    def is_running(self) -> bool:
        return bool(self._app is not None and not self._stopping)

    def _emit_status(self, message: str):
        try:
            self._status_callback(message)
        except Exception:
            logger.exception("Telegram status callback failed")

    def _emit_log(self, message: str):
        try:
            self._log_callback(message)
        except Exception:
            logger.exception("Telegram log callback failed")

    def mirror_chat_event(self, event: dict):
        if not isinstance(event, dict):
            return
        role = (event.get("role") or "").strip().lower()
        text = (event.get("text") or "").strip()
        if not text or role == "user":
            return
        # This is a personal, single-chat assistant, so route replies to
        # whichever chat is configured or most recently messaged the bot —
        # simpler and more robust than matching each reply to the specific
        # incoming message that triggered it (a queue-position mismatch from
        # any extra log event in between would silently drop a real reply).
        chat_id = self._target_chat_id or self._active_chat_id
        if chat_id is None:
            return
        if self._loop is None or self._stopping:
            return
        asyncio.run_coroutine_threadsafe(self._send_chat_message(chat_id, role, text), self._loop)

    async def _send_chat_message(self, chat_id: int, role: str, text: str):
        prefix = "Ruvi AI" if role == "assistant" else "You" if role == "user" else "System"
        payload = f"*{prefix}*: {text}"
        try:
            for part in self._split_reply(payload):
                await self._app.bot.send_message(chat_id=chat_id, text=part)
        except Exception as exc:
            logger.warning("Telegram mirror send failed: %s", exc)

    def start(self, token: str):
        token = (token or "").strip()
        if not token:
            raise ValueError("Telegram bot token is missing.")

        if self.is_running():
            if token == self._token:
                self._emit_status("Telegram bot already running.")
                return
            self.stop()

        self._token = token
        self._stopping = False
        self._thread = threading.Thread(target=self._thread_main, name="TelegramBotThread", daemon=True)
        self._thread.start()
        self._emit_status("Connecting Telegram bot...")

    def stop(self):
        with self._lock:
            if self._stopping:
                return
            self._stopping = True
            loop = self._loop
            thread = self._thread
            self._app = None
            self._loop = None
            self._thread = None

        if loop is not None:
            try:
                asyncio.run_coroutine_threadsafe(asyncio.sleep(0), loop)
            except Exception:
                pass
        if thread is not None:
            thread.join(timeout=5)
        self._emit_status("Telegram bot offline.")

    def _thread_main(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._run())
        except Exception as exc:
            self._emit_status(f"Telegram error: {exc}")
        finally:
            try:
                loop.close()
            except Exception:
                pass
            with self._lock:
                self._app = None
                self._loop = None

    async def _run(self):
        from telegram.ext import Application, MessageHandler, CommandHandler, filters

        app = Application.builder().token(self._token).build()
        self._app = app

        app.add_handler(CommandHandler("start", self._on_start_command))
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self._on_message))

        await app.initialize()
        await app.start()
        await app.updater.start_polling(drop_pending_updates=True)

        try:
            me = await app.bot.get_me()
            self._emit_status(f"Telegram bot online as @{me.username}.")
            self._emit_log(f"SYS: Telegram bot connected as @{me.username}.")
        except Exception:
            self._emit_status("Telegram bot online.")

        try:
            while not self._stopping:
                await asyncio.sleep(0.5)
        finally:
            try:
                await app.updater.stop()
            except Exception:
                pass
            try:
                await app.stop()
            except Exception:
                pass
            try:
                await app.shutdown()
            except Exception:
                pass

    async def _on_start_command(self, update, context):
        await update.message.reply_text(
            "Ruvi AI is connected. Message me anything and I'll pass it to your assistant."
        )

    async def _on_message(self, update, context):
        if self._stopping or update.message is None:
            return
        chat_id = update.effective_chat.id
        self._active_chat_id = chat_id
        content = (update.message.text or "").strip()
        if not content:
            return

        if self._app_submitter is not None:
            try:
                await asyncio.to_thread(self._app_submitter, content, "telegram")
            except Exception as exc:
                logger.warning("Telegram app-submit failed: %s", exc)
                await update.message.reply_text("I couldn't hand that command to Ruvi AI.")
            return

        try:
            reply = await asyncio.to_thread(self._generate_reply, content)
        except Exception as exc:
            reply = f"I hit an error while replying: {exc}"

        reply = self._trim_reply(reply)
        if not reply:
            reply = "I'm here, but I couldn't generate a response right now."

        try:
            for part in self._split_reply(reply):
                await update.message.reply_text(part)
        except Exception:
            await update.message.reply_text(reply[:3800])

    def _split_reply(self, text: str, limit: int = 3800) -> list[str]:
        text = (text or "").strip()
        if len(text) <= limit:
            return [text]
        parts: list[str] = []
        while text:
            if len(text) <= limit:
                parts.append(text)
                break
            cut = text.rfind("\n", 0, limit)
            if cut < 500:
                cut = text.rfind(". ", 0, limit)
            if cut < 500:
                cut = limit
            parts.append(text[:cut].strip())
            text = text[cut:].strip()
        return [p for p in parts if p]

    def _trim_reply(self, text: str) -> str:
        return (text or "").strip().replace("\r\n", "\n")

    def _generate_reply(self, prompt: str) -> str:
        prompt = (prompt or "").strip()
        if not prompt:
            return "Tell me what you need help with."

        keys = _load_api_keys()
        gemini_key = (keys.get("gemini_api_key") or "").strip()
        openrouter_key = (keys.get("openrouter_api_key") or "").strip()
        system_prompt = (
            "You are Ruvi AI inside Telegram. "
            "Be concise, accurate, and helpful. "
            "Keep replies friendly and under 250 words unless the user asks for detail."
        )

        if gemini_key:
            try:
                client = genai.Client(
                    api_key=gemini_key,
                    http_options={"api_version": "v1beta"},
                )
                response = client.models.generate_content(
                    model="gemini-3.6-flash",
                    contents=f"{system_prompt}\n\nUser: {prompt}",
                    config={"temperature": 0.5},
                )
                text = _extract_gemini_text(response)
                if text:
                    return text
            except Exception as exc:
                if not _looks_like_limit_error(exc):
                    logger.warning("Gemini Telegram reply failed, falling back to OpenRouter: %s", exc)

        if openrouter_key:
            try:
                return openrouter_client.chat(
                    prompt,
                    system=system_prompt,
                    temperature=0.5,
                    max_tokens=900,
                ).strip()
            except Exception as exc:
                logger.warning("OpenRouter Telegram reply failed: %s", exc)

        return "I couldn't reach the AI providers right now."
