import asyncio
import inspect
import logging
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from google.genai import types
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from websockets.exceptions import ConnectionClosedError
from websockets.protocol import State

import main
from core.voice_transport import live_audio_data


def test_live_audio_ignores_text_and_thoughts_without_sdk_warning(caplog):
    response = types.LiveServerMessage(
        server_content=types.LiveServerContent(
            model_turn=types.Content(parts=[
                types.Part(text="private thought", thought=True),
                types.Part(text="response"),
                types.Part(inline_data=types.Blob(data=b"first", mime_type="audio/pcm")),
                types.Part(inline_data=types.Blob(data=b"second", mime_type="audio/pcm")),
            ])
        )
    )
    with caplog.at_level(logging.WARNING):
        assert live_audio_data(response) == b"firstsecond"
    assert not caplog.records


def test_live_audio_no_model_turn():
    assert live_audio_data(types.LiveServerMessage()) == b""


def test_safe_send_closes_unsent_coroutine_when_session_is_missing():
    async def scenario():
        async def send():
            pytest.fail("must not send")

        live = SimpleNamespace(session=None, _reconnect_event=asyncio.Event())
        coro = send()
        assert await main.JarvisLive._safe_send(live, coro) is None
        assert inspect.getcoroutinestate(coro) == inspect.CORO_CLOSED
        assert live._session_closed

    asyncio.run(scenario())


@pytest.mark.parametrize("method", ["send_tool_response", "send_client_content"])
@pytest.mark.parametrize("closed_before_send", [False, True])
def test_closed_live_socket_requests_reconnect_without_sending(method, closed_before_send):
    async def scenario():
        send = AsyncMock(side_effect=ConnectionClosedError(None, None))
        session = SimpleNamespace(_ws=SimpleNamespace(
            state=State.CLOSED if closed_before_send else State.OPEN
        ))
        setattr(session, method, send)
        live = SimpleNamespace(
            session=session, _session_ready_event=asyncio.Event(),
            _reconnect_event=asyncio.Event(), _last_live_send=123.0,
        )
        live._session_ready_event.set()
        assert not await main.JarvisLive._send_live(live, method, session=session)
        assert live._reconnect_event.is_set()
        assert live._session_closed
        assert not live._session_ready_event.is_set()
        assert live._last_live_send == 123.0
        assert send.await_count == (0 if closed_before_send else 1)
        if method == "send_client_content":
            assert main.JarvisLive._live_turn_tracker(live).current(session) == (
                None, None
            )

    asyncio.run(scenario())


def test_send_live_tracks_unscoped_client_content_without_a_task_id():
    async def scenario():
        session = SimpleNamespace(send_client_content=AsyncMock())
        live = SimpleNamespace(
            session=session,
            _session_ready_event=asyncio.Event(),
        )

        assert await main.JarvisLive._send_live(
            live,
            "send_client_content",
            session=session,
            turns={"parts": [{"text": "announcement"}]},
            turn_complete=True,
        )

        token, task_id = main.JarvisLive._live_turn_tracker(live).current(session)
        assert token is not None
        assert task_id is None

    asyncio.run(scenario())


def test_stale_session_failure_does_not_close_new_session():
    async def scenario():
        replacement = object()
        live = SimpleNamespace(
            _session_ready_event=asyncio.Event(), _reconnect_event=asyncio.Event(),
            _last_live_send=123.0,
        )

        class OldSession:
            async def send_client_content(self, **_kwargs):
                live.session = replacement
                raise ConnectionClosedError(None, None)

        old = live.session = OldSession()
        live._session_ready_event.set()
        assert not await main.JarvisLive._send_live(live, "send_client_content", session=old)
        assert live._session_ready_event.is_set()
        assert not live._reconnect_event.is_set()
        assert not getattr(live, "_session_closed", False)
        assert live._last_live_send == 123.0

    asyncio.run(scenario())


def test_receive_closed_during_tool_response_releases_and_reconnects():
    async def scenario():
        call = SimpleNamespace(name="test")
        response = SimpleNamespace(server_content=None, tool_call=SimpleNamespace(function_calls=[call]))

        class Session:
            async def receive(self):
                yield response

            async def send_tool_response(self, **_kwargs):
                raise ConnectionClosedError(None, None)

        idle = []
        live = SimpleNamespace(
            session=Session(), _brain_router=SimpleNamespace(backend="gemini"),
            _tools_used=set(), _execute_voice_tool_or_error=AsyncMock(return_value="result"),
            _reconnect_event=asyncio.Event(), _session_ready_event=asyncio.Event(),
            _set_task_idle=idle.append,
        )
        live._session_ready_event.set()
        await main.JarvisLive._receive_audio(live)
        assert idle == [True]
        assert live._reconnect_event.is_set()
        assert not live._session_ready_event.is_set()
        live.ui = SimpleNamespace(write_log=lambda _message: None)
        with pytest.raises(main._ReconnectSignal):
            await main.JarvisLive._watch_reconnect(live)

    asyncio.run(scenario())


def test_receive_socket_close_requests_reconnect():
    async def scenario():
        class Session:
            async def receive(self):
                raise ConnectionClosedError(None, None)
                yield

        idle = []
        live = SimpleNamespace(
            session=Session(), _reconnect_event=asyncio.Event(),
            _session_ready_event=asyncio.Event(), _set_task_idle=idle.append,
        )
        await main.JarvisLive._receive_audio(live)
        assert idle == [True]
        assert live._reconnect_event.is_set()

    asyncio.run(scenario())


def test_live_tool_turn_chain_keeps_its_queue_task_id_until_final_response():
    async def scenario():
        calls = [
            SimpleNamespace(id=f"call-{index}", name=f"tool-{index}", args={})
            for index in range(2)
        ]
        responses = [
            SimpleNamespace(
                server_content=SimpleNamespace(
                    input_transcription=None,
                    model_turn=None,
                    output_transcription=None,
                    turn_complete=True,
                ),
                tool_call=SimpleNamespace(function_calls=[call]),
            )
            for call in calls
        ]
        responses.append(SimpleNamespace(
            server_content=SimpleNamespace(
                input_transcription=None,
                model_turn=None,
                output_transcription=None,
                turn_complete=True,
            ),
            tool_call=None,
        ))

        class Session:
            async def receive(self):
                for response in responses:
                    yield response
                raise ConnectionClosedError(None, None)

            async def send_tool_response(self, **_kwargs):
                return None

        session = Session()
        live = SimpleNamespace(
            session=session,
            _brain_router=SimpleNamespace(backend="gemini"),
            _tools_used=set(),
            _turn_done_event=asyncio.Event(),
            _wake_word_gate=None,
            _interrupted=False,
            _pending_vision=None,
            _vision_close_pending=False,
            _session_ready_event=asyncio.Event(),
            _reconnect_event=asyncio.Event(),
            _set_task_idle=lambda _idle: None,
        )
        live._session_ready_event.set()
        main.JarvisLive._live_turn_tracker(live).register(session, "queued-task")
        observed_task_ids = []

        async def execute_tool(_call, *, task_id=None):
            observed_task_ids.append(task_id)
            return SimpleNamespace(response={})

        live._execute_voice_tool_or_error = execute_tool

        await main.JarvisLive._receive_audio(live)

        assert observed_task_ids == ["queued-task", "queued-task"]

    asyncio.run(scenario())


@pytest.mark.parametrize("operation", ["send", "receive"])
def test_live_exception_group_requests_reconnect_without_hiding_error(operation, caplog):
    async def scenario():
        class Session:
            async def send_client_content(self, **_kwargs):
                raise ExceptionGroup("failed", [ConnectionClosedError(None, None)])

            async def receive(self):
                raise ExceptionGroup("failed", [ConnectionClosedError(None, None)])
                yield

        idle = []
        live = SimpleNamespace(
            session=Session(), _reconnect_event=asyncio.Event(),
            _session_ready_event=asyncio.Event(), _set_task_idle=idle.append,
        )
        if operation == "send":
            assert not await main.JarvisLive._send_live(live, "send_client_content")
        else:
            await main.JarvisLive._receive_audio(live)
            assert idle == [True]
        assert live._session_closed
        assert live._reconnect_event.is_set()
        assert "failed" in caplog.text

    asyncio.run(scenario())


@pytest.mark.parametrize("operation", ["send", "receive"])
def test_live_exception_group_with_cancellation_propagates(operation):
    async def scenario():
        class Session:
            async def send_client_content(self, **_kwargs):
                raise BaseExceptionGroup("cancel", [asyncio.CancelledError()])

            async def receive(self):
                raise BaseExceptionGroup("cancel", [asyncio.CancelledError()])
                yield

        live = SimpleNamespace(session=Session(), _set_task_idle=lambda _: None)
        with pytest.raises(BaseExceptionGroup) as raised:
            if operation == "send":
                await main.JarvisLive._send_live(live, "send_client_content")
            else:
                await main.JarvisLive._receive_audio(live)
        assert raised.value.subgroup(asyncio.CancelledError)

    asyncio.run(scenario())


def test_real_websocket_1008_unwinds_task_group_for_reconnect():
    async def scenario():
        async def close_inactive(websocket):
            await websocket.close(code=1008, reason="Session closed due to client inactivity")

        async with serve(close_inactive, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            async with connect(f"ws://127.0.0.1:{port}") as websocket:
                class Session:
                    async def receive(self):
                        yield await websocket.recv()

                idle = []
                live = SimpleNamespace(
                    session=Session(), _reconnect_event=asyncio.Event(),
                    _session_ready_event=asyncio.Event(), _set_task_idle=idle.append,
                    ui=SimpleNamespace(write_log=lambda _message: None),
                )
                live._session_ready_event.set()
                with pytest.raises(ExceptionGroup) as raised:
                    async with asyncio.TaskGroup() as group:
                        group.create_task(main.JarvisLive._watch_reconnect(live))
                        group.create_task(main.JarvisLive._receive_audio(live))
                assert main._is_reconnect_signal(raised.value)
                assert idle == [True]
                assert not live._session_ready_event.is_set()

    asyncio.run(scenario())


def test_keepalive_only_after_idle_and_not_for_local_provider(monkeypatch):
    monkeypatch.setattr(main, "_LIVE_KEEPALIVE_SECONDS", 0.06)

    async def scenario():
        frames = []
        received = asyncio.Event()

        class Session:
            async def send_realtime_input(self, *, audio):
                frames.append(audio)
                received.set()

        live = SimpleNamespace(
            session=Session(), out_queue=asyncio.Queue(), _engine_caps=None,
            _last_audio_sent=time.monotonic(),
        )
        task = asyncio.create_task(main.JarvisLive._send_realtime(live))
        keepalive = asyncio.create_task(main.JarvisLive._keepalive_loop(live))
        await asyncio.sleep(0.03)
        assert frames == []
        live.out_queue.put_nowait({"data": b"voice", "mime_type": "audio/pcm"})
        await asyncio.wait_for(received.wait(), 1)
        received.clear()
        await asyncio.sleep(0.035)
        assert len(frames) == 1
        await asyncio.wait_for(received.wait(), 1)
        assert frames[1] == {"data": b"\x00" * 320, "mime_type": "audio/pcm;rate=16000"}
        task.cancel()
        keepalive.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(asyncio.CancelledError):
            await keepalive

        live._engine_caps = object()
        frames.clear()
        local_task = asyncio.create_task(main.JarvisLive._send_realtime(live))
        await main.JarvisLive._keepalive_loop(live)
        await asyncio.sleep(0.1)
        assert not frames
        local_task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await local_task

    asyncio.run(scenario())


def test_keepalive_stops_when_session_closes(monkeypatch):
    monkeypatch.setattr(main, "_LIVE_KEEPALIVE_SECONDS", 0.02)

    async def scenario():
        session = SimpleNamespace(send_realtime_input=AsyncMock())
        live = SimpleNamespace(
            session=session, _engine_caps=None, _last_audio_sent=time.monotonic(),
            _session_closed=False,
        )
        task = asyncio.create_task(main.JarvisLive._keepalive_loop(live))
        await asyncio.sleep(0)
        live._session_closed = True
        await asyncio.wait_for(task, 1)
        session.send_realtime_input.assert_not_awaited()

    asyncio.run(scenario())
