import asyncio
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from core.ambient_presence import AmbientPresence
from core.idea_incubator import IdeaIncubator
from core.proactive_engine import ProactiveEngine


class Context:
    def __init__(self, category="relax"):
        self.value = {
            "window_category": category,
            "idle_minutes": 0,
            "locked": False,
            "time_of_day": "mattina",
            "calendar": {"status": "free"},
        }

    def get_context(self):
        return dict(self.value)


class Clock:
    def __init__(self):
        self.value = 100.0

    def __call__(self):
        return self.value


def _due_store(tmp_path, now, text):
    store = IdeaIncubator(tmp_path / "ideas.json", clock=lambda: now)
    idea = store.save(text)
    store.update(idea["id"], remind_at=(now - timedelta(minutes=1)).isoformat())
    return store, idea


def test_due_idea_is_emitted_once_within_24_hour_cooldown(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_IDEA_INCUBATOR", "1")
    now = datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
    wall_now = [now]
    store = IdeaIncubator(
        tmp_path / "ideas.json",
        clock=lambda: wall_now[0],
    )
    idea = store.save("Idea privata")
    store.update(
        idea["id"],
        remind_at=(now - timedelta(minutes=1)).isoformat(),
    )
    clock = Clock()
    context = Context()
    engine = ProactiveEngine(
        context,
        lambda _event: True,
        idea_incubator=store,
        clock=clock,
        now=lambda: wall_now[0],
    )

    event = engine.tick()

    assert event.kind == "idea_reminder"
    assert "Idea privata" in event.detail
    assert "Idea privata" not in event.prompt()
    engine.complete(event, delivered=True)
    assert store.due_for_reminder(now + timedelta(hours=23, minutes=59)) == []
    assert store.get(idea["id"])["last_reminded_at"] is not None
    wall_now[0] += timedelta(hours=24)
    clock.value += 900
    repeated = engine.tick()
    assert repeated.kind == "idea_reminder"
    assert repeated.key != event.key


def test_focus_delivers_idea_only_to_local_ui(monkeypatch, tmp_path):
    from main import JarvisLive

    monkeypatch.setenv("JARVIS_IDEA_INCUBATOR", "1")
    now = datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
    store, _idea = _due_store(tmp_path, now, "Testo riservato dell'idea")
    context = Context(category="editor di codice")
    ambient = AmbientPresence(context)
    ambient.set_mode("focus")
    engine = ProactiveEngine(
        context,
        lambda _event: True,
        ambient=ambient,
        idea_incubator=store,
        now=lambda: now,
    )
    event = engine.tick()
    shown, sent, logs = [], [], []

    class Session:
        async def send_client_content(self, **kwargs):
            sent.append(kwargs)

    live = SimpleNamespace(
        _ambient=ambient,
        _proactive=engine,
        _hud=SimpleNamespace(push_chat=lambda *args: shown.append(args)),
        ui=SimpleNamespace(write_log=logs.append, muted=False),
        session=Session(),
        _speaking_lock=threading.Lock(),
        _is_speaking=False,
        _session_ready_event=threading.Event(),
        _task_idle_event=threading.Event(),
        _last_user_speech=-100000,
        _set_task_idle=lambda _idle: None,
    )
    live._task_idle_event.set()

    asyncio.run(JarvisLive._deliver_proactive_event(live, event))

    assert shown == [("assistant", event.detail)]
    assert sent == []
    assert all("Testo riservato" not in message for message in logs)
    idea_id = event.key.partition(":")[2].partition(":")[0]
    assert store.get(idea_id)["last_reminded_at"] is not None


def test_available_presence_speaks_generic_idea_reminder(monkeypatch, tmp_path):
    from main import JarvisLive

    monkeypatch.setenv("JARVIS_IDEA_INCUBATOR", "1")
    now = datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
    store, _idea = _due_store(tmp_path, now, "Testo non inviato al cloud")
    context = Context(category="relax")
    ambient = AmbientPresence(context)
    engine = ProactiveEngine(
        context,
        lambda _event: True,
        ambient=ambient,
        idea_incubator=store,
        now=lambda: now,
    )
    event = engine.tick()
    shown, sent, logs = [], [], []

    class Session:
        async def send_client_content(self, **kwargs):
            sent.append(kwargs)

    live = SimpleNamespace(
        _ambient=ambient,
        _proactive=engine,
        _hud=SimpleNamespace(push_chat=lambda *args: shown.append(args)),
        ui=SimpleNamespace(write_log=logs.append, muted=False),
        session=Session(),
        _speaking_lock=threading.Lock(),
        _is_speaking=False,
        _session_ready_event=threading.Event(),
        _task_idle_event=threading.Event(),
        _last_user_speech=-100000,
        _set_task_idle=lambda _idle: None,
    )
    live._session_ready_event.set()
    live._task_idle_event.set()

    asyncio.run(JarvisLive._deliver_proactive_event(live, event))

    assert len(sent) == 1
    voice_prompt = sent[0]["turns"]["parts"][0]["text"]
    assert "Testo non inviato al cloud" not in voice_prompt
    assert shown == [("assistant", event.detail)]
    assert all("Testo non inviato al cloud" not in message for message in logs)
    idea_id = event.key.partition(":")[2].partition(":")[0]
    assert store.get(idea_id)["last_reminded_at"] is not None
