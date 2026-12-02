"""Canonical provider protocols and Live-shaped event types used across Jarvis.

Defining these capability interfaces inside ``capabilities/`` inverts the
dependency direction so core, orchestrator, and capability layers never depend
on ``providers.*`` implementations.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Optional, Protocol, Sequence


@dataclass
class Transcription:
    text: str = ""


@dataclass
class FunctionCall:
    id: str = ""
    name: str = ""
    args: dict = field(default_factory=dict)


@dataclass
class ToolCall:
    function_calls: list[FunctionCall] = field(default_factory=list)


@dataclass
class ServerContent:
    output_transcription: Optional[Transcription] = None
    input_transcription: Optional[Transcription] = None
    turn_complete: bool = False
    interrupted: bool = False


@dataclass
class Msg:
    """One event out of `Engine.receive()`, shaped like the SDK's own."""

    data: Optional[bytes] = None
    server_content: Optional[ServerContent] = None
    tool_call: Optional[ToolCall] = None
    session_resumption_update: Any = None

    @staticmethod
    def audio(pcm: bytes) -> "Msg":
        return Msg(data=pcm)

    @staticmethod
    def said(text: str) -> "Msg":
        """What the assistant is saying — feeds the log AND the avatar's mouth."""
        return Msg(server_content=ServerContent(output_transcription=Transcription(text)))

    @staticmethod
    def heard(text: str) -> "Msg":
        """What the user said — feeds the log and the self-echo guard's clock."""
        return Msg(server_content=ServerContent(input_transcription=Transcription(text)))

    @staticmethod
    def turn_end() -> "Msg":
        return Msg(server_content=ServerContent(turn_complete=True))

    @staticmethod
    def calls(items: Sequence[FunctionCall]) -> "Msg":
        return Msg(tool_call=ToolCall(list(items)))


class Engine(Protocol):
    """Conversational engine contract (`gemini_live` or local `pipeline`)."""

    caps: dict

    async def send_realtime_input(self, *, audio) -> None: ...

    async def send_client_content(self, *, turns, turn_complete: bool = True) -> None: ...

    async def send_tool_response(self, *, function_responses) -> None: ...

    def receive(self) -> AsyncIterator[Msg]: ...

    async def close(self) -> None: ...


class LLM(Protocol):
    """Text/tool chat protocol implemented by provider adapters."""

    caps: dict

    async def chat(
        self,
        messages: list[dict],
        tools: list[dict] | None = None,
        *,
        stream: bool = True,
    ) -> AsyncIterator[dict]: ...


class STT(Protocol):
    """Speech-to-text streaming/chunk protocol."""

    caps: dict

    async def transcribe(
        self, pcm: bytes, sample_rate: int = 16000, language: str = ""
    ) -> str: ...


class TTS(Protocol):
    """Text-to-speech 24 kHz mono PCM stream protocol."""

    caps: dict

    async def speak(self, text: str, voice: str = "") -> AsyncIterator[bytes]: ...


__all__ = [
    "Engine",
    "FunctionCall",
    "LLM",
    "Msg",
    "STT",
    "ServerContent",
    "TTS",
    "ToolCall",
    "Transcription",
]
