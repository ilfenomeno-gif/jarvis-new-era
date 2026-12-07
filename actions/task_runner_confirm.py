from core import task_runner


def task_runner_confirm(parameters: dict, **_ignored) -> str:
    runner = task_runner.get_runner()
    return runner.confirm() if runner else "The TaskRunner is not available yet."


TOOL = {
    "name": "task_runner_confirm",
    "description": (
        "When keyed HUD approval is enabled, call this to show the on-screen approval for "
        "a paused TaskRunner task; only the user can approve it. Otherwise call it only "
        "after the user explicitly said yes. Use task_runner_cancel to cancel the task."
    ),
    "risk_class": "read",
    "parameters": {"type": "OBJECT", "properties": {}, "required": []},
    "handler": task_runner_confirm,
}
