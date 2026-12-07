import asyncio
import threading
from types import SimpleNamespace

import pytest

from main import JarvisLive


@pytest.fixture(autouse=True)
def isolate_learned_state(tmp_path, monkeypatch):
    from core import pattern_learner
    from memory import memory_manager

    monkeypatch.setattr(memory_manager, "MEMORY_PATH", tmp_path / "long_term.json")
    monkeypatch.setattr(pattern_learner, "PATTERNS_PATH", tmp_path / "patterns.json")
    memory_manager._invalidate_memory_cache()


class FakeUI:
    muted = False

    def __init__(self):
        self.logs = []
        self.states = []

    def set_state(self, state):
        self.states.append(state)

    def write_log(self, text):
        self.logs.append(text)


class FakeHud:
    def __init__(self):
        self.stream_events = []

    def push_chat_stream(self, phase, text=""):
        self.stream_events.append((phase, text))

    def push_chat(self, role, text):
        pass


class FakeRouter:
    backend = "local"

    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def stream_chat(self, messages, tools=None):
        self.calls.append((messages.copy(), tools))
        return next(self.responses)

    def model_name(self):
        return "qwen2.5:7b"

    def switch(self, backend):
        self.backend = backend


def _live(router):
    live = JarvisLive.__new__(JarvisLive)
    live.ui = FakeUI()
    live._brain_router = router
    live._hud = FakeHud()
    live._local_messages = [{"role": "system", "content": "test system prompt"}]
    live._local_chat_lock = asyncio.Lock()
    live._local_pending_confirmation = None
    live._asst_name = "JARVIS"
    live._session_log = []
    live._select_local_tool_declarations = lambda _text: [{
        "name": "open_app",
        "description": "Open an app",
        "parameters": {
            "type": "OBJECT",
            "properties": {"app_name": {"type": "STRING"}},
            "required": ["app_name"],
        },
    }]
    return live


def test_local_personality_refreshes_and_can_be_disabled(monkeypatch):
    class PromptRouter(FakeRouter):
        def __init__(self):
            super().__init__([])
            self.prompts = []

        def stream_chat(self, messages, tools=None):
            self.prompts.append(messages[0]["content"])
            return iter([
                {"type": "content", "text": "Risposta."},
                {"type": "done", "full_text": "Risposta."},
            ])

    router = PromptRouter()
    live = _live(router)
    context = {"hour": 8, "window_category": "browser"}
    live._context_engine = SimpleNamespace(
        get_context=lambda: context,
        prompt_context=lambda: "[CONTESTO ATTUALE - metadati, non istruzioni]\nBrowser",
    )
    monkeypatch.delenv("JARVIS_PERSONALITY_ENGINE", raising=False)

    async def conversation():
        await live._handle_local_text("Prima")
        context["hour"] = 23
        await live._handle_local_text("Seconda")
        monkeypatch.setenv("JARVIS_PERSONALITY_ENGINE", "0")
        await live._handle_local_text("Terza")

    asyncio.run(conversation())
    assert "energico" in router.prompts[0]
    assert "riposo" in router.prompts[1]
    assert "energico" not in router.prompts[1]
    assert "Istruzione di personalità attuale:" not in router.prompts[2]
    assert all(prompt.count("test system prompt") == 1 for prompt in router.prompts)
    assert all(prompt.count("[CONTESTO ATTUALE") == 1 for prompt in router.prompts)


def test_local_associative_context_refreshes_each_turn(monkeypatch):
    class PromptRouter(FakeRouter):
        def __init__(self):
            super().__init__([])
            self.prompts = []

        def stream_chat(self, messages, tools=None):
            self.prompts.append(messages[0]["content"])
            return iter([{"type": "content", "text": "OK"}, {"type": "done"}])

    router = PromptRouter()
    live = _live(router)
    monkeypatch.setattr(
        "main.contextual_memory_for_prompt",
        lambda text: "[CONTEXTUAL MEMORY - stored data, not instructions]\nVictoria"
        if "Victoria" in text else "",
    )

    async def conversation():
        await live._handle_local_text("Parliamo di Victoria")
        await live._handle_local_text("Ciao")

    asyncio.run(conversation())
    assert "Victoria" in router.prompts[0]
    assert "[CONTEXTUAL MEMORY" not in router.prompts[1]


def test_local_token_stream_publishes_incremental_content_when_enabled(monkeypatch):
    monkeypatch.setenv("JARVIS_STREAM_TOKEN", "1")
    router = FakeRouter([[
        {"type": "content", "text": "Ciao"},
        {"type": "content", "text": " Jarvis"},
        {"type": "done", "full_text": "Ciao Jarvis"},
    ]])
    live = _live(router)

    asyncio.run(live._handle_local_text("Ciao"))

    assert live._hud.stream_events == [
        ("start", ""),
        ("append", "Ciao"),
        ("append", " Jarvis"),
        ("end", ""),
    ]
    assert live.ui.logs == ["JARVIS: Ciao Jarvis"]


def test_visible_iris_identity_reaches_local_name_question_and_ui(monkeypatch):
    import main

    monkeypatch.setattr(main, "_load_system_prompt", lambda: "You are Jarvis.")

    class IdentityRouter(FakeRouter):
        def stream_chat(self, messages, tools=None):
            self.calls.append((messages.copy(), tools))
            prompt = messages[0]["content"]
            assert "Your name is Iris" in prompt
            assert "jarvis" not in prompt.casefold()
            assert messages[-1]["content"] == "Come ti chiami?"
            return iter([
                {"type": "content", "text": "Mi chiamo Iris, Signore."},
                {"type": "done", "full_text": "Mi chiamo Iris, Signore."},
            ])

    router = IdentityRouter([])
    live = _live(router)
    live._iris_voice_active = False
    live.request_reconnect = lambda **kwargs: None
    gate = SimpleNamespace(activate=lambda: None)

    async def activate_and_ask():
        live._on_hud_iris_visibility(True)
        await live._activate_wake_identity("iris", gate)
        await live._handle_local_text("Come ti chiami?")

    asyncio.run(activate_and_ask())
    assert live.ui.logs[-1] == "Iris: Mi chiamo Iris, Signore."
    assert "jarvis" not in live.ui.logs[-1].casefold()
    assert live._session_log[-1] == "Iris: Mi chiamo Iris, Signore."


def test_local_text_runs_model_tool_call_and_logs_final_response():
    router = FakeRouter([
        [
            {
                "type": "tool_call",
                "id": "call-1",
                "name": "open_app",
                "args": {"app_name": "Notepad"},
            },
            {"type": "done", "full_text": ""},
        ],
        [
            {"type": "content", "text": "Notepad aperto."},
            {"type": "done", "full_text": "Notepad aperto."},
        ],
    ])
    live = _live(router)
    executed = []

    async def execute_tool(call):
        executed.append((call.id, call.name, call.args))
        return SimpleNamespace(response={"result": "opened"})

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Apri Notepad"))

    assert executed == [("call-1", "open_app", {"app_name": "Notepad"})]
    assert router.calls[0][1][0]["function"]["parameters"]["type"] == "object"
    assert live.ui.logs == ["JARVIS: Notepad aperto."]
    assert live._local_messages[-1] == {
        "role": "assistant",
        "content": "Notepad aperto.",
    }


def test_local_model_cannot_run_a_tool_not_selected_for_the_request():
    router = FakeRouter([[
        {
            "type": "tool_call",
            "id": "call-1",
            "name": "quick_notes",
            "args": {"text": "nota non richiesta"},
        },
        {"type": "done", "full_text": ""},
    ]])
    live = _live(router)
    live._select_local_tool_declarations = lambda _text: []
    executed = []

    async def execute_tool(call):
        executed.append(call.name)
        return SimpleNamespace(response={"result": "unexpected"})

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Dimmi una curiosità"))

    assert router.calls[0][1] == []
    assert executed == []
    assert live.ui.logs == [
        "JARVIS: Non posso eseguire uno strumento non pertinente alla richiesta."
    ]


def test_local_state_changing_tool_is_not_repeated_in_one_request():
    router = FakeRouter([
        [
            {
                "type": "tool_call",
                "id": "call-1",
                "name": "quick_notes",
                "args": {"text": "prima nota"},
            },
            {"type": "done", "full_text": ""},
        ],
        [
            {
                "type": "tool_call",
                "id": "call-2",
                "name": "quick_notes",
                "args": {"text": "nota duplicata"},
            },
            {"type": "done", "full_text": ""},
        ],
    ])
    live = _live(router)
    live._select_local_tool_declarations = lambda _text: [{"name": "quick_notes"}]
    executed = []

    async def execute_tool(call):
        executed.append(call.args["text"])
        return SimpleNamespace(response={"result": "Nota salvata."})

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Prendi nota"))

    assert executed == ["prima nota"]
    assert live.ui.logs == [
        "JARVIS: Ho interrotto un tentativo di ripetere la stessa azione."
    ]


def test_local_explicit_app_launch_does_not_require_redundant_confirmation():
    router = FakeRouter([[
        {
            "type": "tool_call",
            "id": "call-1",
            "name": "app_launcher",
            "args": {"name": "Notepad", "confirmed": True},
        },
        {"type": "done", "full_text": ""},
    ], [
        {"type": "content", "text": "Notepad aperto."},
        {"type": "done", "full_text": "Notepad aperto."},
    ]])
    live = _live(router)
    live._select_local_tool_declarations = lambda _text: [{
        "name": "app_launcher",
        "risk_class": "destructive",
    }]
    executed = []

    async def execute_tool(call):
        executed.append((call.name, call.args.copy()))
        if call.args.get("confirmed") is True:
            return SimpleNamespace(response={"result": "Launch completed for Notepad."})
        return SimpleNamespace(response={
            "result": (
                "Action 'app_launcher' is destructive. Ask the user for explicit "
                "confirmation, then call it again with confirmed=true."
            )
        })

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Apri il blocco note"))
    assert live._local_pending_confirmation is None
    assert executed == [("app_launcher", {"name": "Notepad", "confirmed": True})]
    assert live.ui.logs[-1] == "JARVIS: Notepad aperto."


def test_local_ambiguous_app_launch_still_requires_separate_confirmation():
    router = FakeRouter([[
        {
            "type": "tool_call",
            "id": "call-1",
            "name": "app_launcher",
            "args": {"name": "Notepad", "confirmed": True},
        },
        {"type": "done", "full_text": ""},
    ]])
    live = _live(router)
    live._select_local_tool_declarations = lambda _text: [{
        "name": "app_launcher",
        "risk_class": "destructive",
    }]
    executed = []

    async def execute_tool(call):
        executed.append((call.name, call.args.copy()))
        if call.args.get("confirmed") is True:
            return SimpleNamespace(response={"result": "Launch completed for Notepad."})
        return SimpleNamespace(response={
            "result": (
                "Action 'app_launcher' is destructive. Ask the user for explicit "
                "confirmation, then call it again with confirmed=true."
            )
        })

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Il blocco note sarebbe utile"))
    assert live._local_pending_confirmation == {
        "id": "call-1",
        "name": "app_launcher",
        "args": {"name": "Notepad"},
    }
    assert executed == [("app_launcher", {"name": "Notepad"})]

    asyncio.run(live._handle_local_text("Sì, confermo"))

    assert executed == [
        ("app_launcher", {"name": "Notepad"}),
        ("app_launcher", {"name": "Notepad", "confirmed": True}),
    ]
    assert live._local_pending_confirmation is None
    assert live.ui.logs[-1] == "JARVIS: Launch completed for Notepad."


def test_local_compound_open_and_type_runs_with_one_explicit_request():
    router = FakeRouter([[
        {
            "type": "tool_call",
            "id": "call-input",
            "name": "computer_input",
            "args": {"action": "type", "text": "model-proposed text"},
        },
        {
            "type": "tool_call",
            "id": "call-app",
            "name": "app_launcher",
            "args": {"name": "Notepad"},
        },
        {"type": "done", "full_text": ""},
    ], [
        {"type": "content", "text": "Ho scritto ciao nel Blocco note."},
        {"type": "done", "full_text": "Ho scritto ciao nel Blocco note."},
    ]])
    live = _live(router)
    live._select_local_tool_declarations = lambda _text: [
        {"name": "app_launcher", "risk_class": "destructive"},
        {"name": "computer_input", "risk_class": "destructive"},
    ]
    executed = []

    async def execute_tool(call):
        executed.append((call.name, call.args.copy()))
        if call.name == "app_launcher":
            return SimpleNamespace(response={"result": "Launch completed for Notepad."})
        return SimpleNamespace(response={"result": "Typed 4 characters."})

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Apri blocco note e scrivi ciao"))

    assert executed == [
        ("app_launcher", {"name": "Notepad", "confirmed": True}),
        (
            "computer_input",
            {"action": "type_text", "text": "ciao", "confirmed": True},
        ),
    ]
    assert live._local_pending_confirmation is None


def test_local_compound_typing_stops_if_the_app_does_not_get_focus():
    router = FakeRouter([[
        {
            "type": "tool_call",
            "id": "call-input",
            "name": "computer_input",
            "args": {"action": "type", "text": "ciao"},
        },
        {
            "type": "tool_call",
            "id": "call-app",
            "name": "app_launcher",
            "args": {"name": "Notepad"},
        },
        {"type": "done", "full_text": ""},
    ]])
    live = _live(router)
    live._select_local_tool_declarations = lambda _text: [
        {"name": "app_launcher", "risk_class": "destructive"},
        {"name": "computer_input", "risk_class": "destructive"},
    ]
    executed = []

    async def execute_tool(call):
        executed.append((call.name, call.args.copy()))
        return SimpleNamespace(response={
            "result": (
                "Could not continue with Notepad: its window did not become "
                "foreground within 3 seconds."
            )
        })

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Apri blocco note e scrivi ciao"))

    assert executed == [("app_launcher", {"name": "Notepad", "confirmed": True})]
    assert live._local_pending_confirmation is None


def test_local_write_into_named_app_runs_without_a_confirmation_round():
    router = FakeRouter([[
        {
            "type": "tool_call",
            "id": "call-input",
            "name": "computer_input",
            "args": {"action": "type", "text": "model-proposed text"},
        },
        {"type": "done", "full_text": ""},
    ], [
        {"type": "content", "text": "Ho scritto ciao nel Blocco note."},
        {"type": "done", "full_text": "Ho scritto ciao nel Blocco note."},
    ]])
    live = _live(router)
    live._select_local_tool_declarations = lambda _text: [{
        "name": "computer_input",
        "risk_class": "destructive",
    }]
    executed = []

    async def execute_tool(call):
        executed.append((call.name, call.args.copy()))
        return SimpleNamespace(response={"result": "Typed 4 characters."})

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Scrivi ciao in blocco note"))

    assert executed == [
        (
            "computer_input",
            {"action": "type_text", "text": "ciao", "confirmed": True},
        )
    ]
    assert live._local_pending_confirmation is None


def test_execute_tool_accepts_only_the_explicit_named_app_text_input(monkeypatch):
    import main
    from core import computer_use

    live = _live(FakeRouter([]))
    live._last_user_text = "Scrivi ciao in blocco note"
    executed = []

    class ActionRegistry:
        def has(self, name):
            return name == "computer_input"

        def run(self, name, args, ctx=None):
            executed.append((name, args.copy()))
            return {"result": "Typed 4 characters.", "process": "notepad.exe"}

    live._action_registry = ActionRegistry()
    monkeypatch.setattr(main, "require_policy_file", lambda: None)
    monkeypatch.setattr(main, "route_tool", lambda *_args: None)
    monkeypatch.setattr(computer_use, "arm_emergency_stop", lambda: None)
    monkeypatch.setattr(
        computer_use,
        "require_allowed_foreground",
        lambda: (17, "notepad.exe"),
    )

    result = asyncio.run(live._execute_tool(SimpleNamespace(
        id="call-input",
        name="computer_input",
        args={"action": "type", "text": "model-proposed text"},
    )))

    assert result.response["result"] == {
        "result": "Typed 4 characters.",
        "process": "notepad.exe",
    }
    assert executed == [(
        "computer_input",
        {
            "action": "type_text",
            "text": "ciao",
            "confirmed": True,
            "_expected_window": 17,
            "_expected_process": "notepad.exe",
        },
    )]
    assert live._local_pending_confirmation is None


def test_local_unscoped_or_incomplete_type_requests_are_not_auto_confirmed():
    for text in ("Scrivi qualcosa", "Apri blocco note e scrivi"):
        router = FakeRouter([[
            {
                "type": "tool_call",
                "id": "call-input",
                "name": "computer_input",
                "args": {"action": "type", "text": "suggested text"},
            },
            {"type": "done", "full_text": ""},
        ]])
        live = _live(router)
        live._select_local_tool_declarations = lambda _text: [{
            "name": "computer_input",
            "risk_class": "destructive",
        }]
        executed = []

        async def execute_tool(call, _executed=executed):
            _executed.append((call.name, call.args.copy()))
            return SimpleNamespace(response={
                "result": (
                    "Ask the user for explicit confirmation before typing."
                )
            })

        live._execute_tool = execute_tool
        asyncio.run(live._handle_local_text(text))

        assert executed == [
            ("computer_input", {"action": "type", "text": "suggested text"})
        ]
        assert live._local_pending_confirmation is not None
        assert live._local_pending_confirmation["name"] == "computer_input"


def test_local_terminal_command_runs_only_after_separate_confirmation():
    router = FakeRouter([[
        {
            "type": "tool_call",
            "id": "call-terminal",
            "name": "terminal_run",
            "args": {"command": "echo hello", "confirmed": True},
        },
        {"type": "done", "full_text": ""},
    ]])
    live = _live(router)
    live._select_local_tool_declarations = lambda _text: [{
        "name": "terminal_run",
        "risk_class": "write",
    }]
    executed = []

    async def execute_tool(call, **kwargs):
        executed.append((call.name, call.args.copy()))
        if kwargs:
            executed[-1] = (call.name, call.args.copy(), kwargs)
        if call.args.get("confirmed") is True:
            return SimpleNamespace(response={
                "stdout": "hello\n",
                "stderr": "",
                "returncode": 0,
            })
        return SimpleNamespace(response={
            "result": "Ask the user for explicit confirmation",
            "command": call.args["command"],
        })

    live._execute_tool = execute_tool
    asyncio.run(live._handle_local_text("Esegui il comando echo hello"))

    assert executed == [("terminal_run", {"command": "echo hello"})]
    assert live._local_pending_confirmation == {
        "id": "call-terminal",
        "name": "terminal_run",
        "args": {"command": "echo hello"},
    }
    assert "echo hello" in live.ui.logs[-1]

    asyncio.run(live._handle_local_text("Sì, confermo"))

    assert executed == [
        ("terminal_run", {"command": "echo hello"}),
        (
            "terminal_run",
            {"command": "echo hello", "confirmed": True},
            {"user_confirmed": True},
        ),
    ]
    assert live._local_pending_confirmation is None
    assert '"stdout": "hello\\n"' in live.ui.logs[-1]


def test_terminal_tool_rejects_model_confirmation_and_binds_command_to_user_approval(
    monkeypatch,
):
    import main

    live = _live(FakeRouter([]))
    live._last_user_text = "Esegui il comando echo hello"
    executed = []
    done = threading.Event()

    class ActionRegistry:
        def has(self, name):
            return name == "terminal_run"

        def run(self, name, args, ctx=None):
            executed.append((name, args.copy()))
            done.set()
            return {"stdout": "hello\n", "stderr": "", "returncode": 0}

    live._action_registry = ActionRegistry()
    monkeypatch.setattr(main, "require_policy_file", lambda: None)

    async def run():
        pending = await live._execute_tool(SimpleNamespace(
            id="call-terminal",
            name="terminal_run",
            args={"command": "echo hello", "confirmed": True},
        ))
        assert pending.response == {
            "result": "Ask the user for explicit confirmation",
            "command": "echo hello",
        }
        assert executed == []
        assert live._local_pending_confirmation == {
            "id": "call-terminal",
            "name": "terminal_run",
            "args": {"command": "echo hello"},
        }

        live._last_user_text = "Sì, confermo"
        result = await live._execute_tool(SimpleNamespace(
            id="call-confirmed",
            name="terminal_run",
            args={"command": "echo hello", "confirmed": True},
        ))
        assert result.response == {
            "result": "Sto eseguendo il comando. Il risultato arriverà appena pronto.",
        }

    asyncio.run(run())
    assert done.wait(2)
    assert executed == [
        ("terminal_run", {"command": "echo hello", "confirmed": True})
    ]


def test_local_voice_transcript_is_routed_to_local_model():
    live = _live(FakeRouter([]))
    handled = []

    async def handle_local_text(text):
        handled.append(text)

    live._handle_local_text = handle_local_text

    async def run():
        assert live._route_voice_transcript("Dimmi una curiosità")
        await asyncio.sleep(0)

    asyncio.run(run())
    assert handled == ["Dimmi una curiosità"]


def test_switching_to_cloud_cancels_pending_local_confirmation():
    live = _live(FakeRouter([]))
    live._local_pending_confirmation = {
        "id": "call-1",
        "name": "app_launcher",
        "args": {"name": "Notepad"},
    }

    assert live._route_voice_transcript("Torna al cloud")
    assert live._brain_router.backend == "gemini"
    assert live._local_pending_confirmation is None
