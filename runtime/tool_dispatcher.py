"""Table-driven tool dispatcher and confirmation middleware extracted from main.py."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import traceback
from contextlib import suppress
from pathlib import Path

from core import outcome
from runtime import get_main_module as _main

_UNTRUSTED_RESULT_TOOLS = frozenset({
    "web_search",
    "read_active_page",
    "read_page",
    "n8n_bridge",
    "file_processor",
    "large_file_reader",
    "workspace_reader",
    "browser_control",
    "accessibility_read_screen",
})


def _wrap_untrusted_result(name: str, result, args: dict | None = None):
    if not isinstance(result, str) or not result:
        return result
    if name not in _UNTRUSTED_RESULT_TOOLS and not name.startswith(("mcp_", "n8n_")):
        return result
    if name == "file_processor" and str((args or {}).get("action") or "").lower() == "run":
        return result
    if "<<<UNTRUSTED source=" in result:
        return result
    if result.startswith(("Ask the user", "Execution blocked:", "Action blocked")):
        return result
    from core.untrusted_wrapper import is_verify_v1_enabled, wrap_untrusted

    if is_verify_v1_enabled():
        return wrap_untrusted(result, name, force=True)
    return outcome.untrusted(name, result)


def _fn_response(fc, response: dict):
    types = _main()._lazy("types")
    return types.FunctionResponse(
        id=getattr(fc, "id", None),
        name=getattr(fc, "name", None),
        response=response,
    )


def _guard_correlation_and_policy(live, fc, task_id: str | None):
    main = _main()
    state = live._queue_command_state_for_task(task_id)
    if task_id is not None and (state is None or state.cancel_signal.is_set()):
        return None, _fn_response(
            fc, {"error": "La richiesta originale è scaduta; azione non eseguita."},
        )
    main.require_policy_file()
    cancel_signal = state.cancel_signal if state is not None else None
    if cancel_signal is not None:
        try:
            cancel_signal.raise_if_cancelled()
        except main.CommandCancelled as exc:
            return None, _fn_response(fc, {"error": f"Azione annullata: {exc}"})
    return cancel_signal, None


def _log_and_route(live, fc, name: str, args: dict):
    main = _main()
    if name in {"capture_and_analyze_screen", "screen_process"}:
        live._vision_tool_last_run = time.monotonic()
    approval = live._harness_approval_decision(name, args)
    if approval is not None and not approval.allowed:
        return _fn_response(
            fc,
            {
                "result": "Action blocked by harness approval policy.",
                "reason": approval.reason,
                "risk_level": approval.risk_level,
            },
        )
    logged_args = main._tool_arguments_for_log(name, dict(args))
    if name == "open_website" and "url" in logged_args:
        logged_args["url"] = "[URL REDACTED]"
    if name == "computer_input" and "text" in logged_args:
        logged_args["text"] = "[REDACTED]"
    if name == "agent_loop" and "goal" in logged_args:
        logged_args["goal"] = "[GOAL REDACTED]"
    if name == "remember_target_alias":
        logged_args = {"kind": logged_args.get("kind"), "target": "[REDACTED]", "alias": "[REDACTED]"}
    if name == "propose_rule_update":
        logged_args = {"rule": "[REDACTED]"}
    main._live_log(f"[JARVIS] 🔧 {name}  {logged_args}")
    live.ui.set_state("THINKING")

    decision = main.route_tool(name, args, live._last_user_text)
    if decision and decision.blocked:
        return _fn_response(
            fc, {"result": decision.clarification, "blocked": True},
        )
    return None


def _resolve_target_aliases(name: str, args: dict, user_text: str) -> dict:
    from core.target_aliases import lookup_alias, mentioned

    if name == "file_processor":
        field, kind = "file_path", "file"
    elif name == "open_website":
        field, kind = "url", "site"
    else:
        return args
    requested = args.get(field)
    if not isinstance(requested, str):
        return args
    alias = lookup_alias(requested, kind)
    if not alias:
        return args
    if not mentioned(user_text, requested):
        raise ValueError("L'alias non è stato richiesto nel messaggio corrente.")
    if kind == "file":
        from core.guardrails import resolve_safe_path

        path = resolve_safe_path(alias["target"])
        if not path.is_file():
            raise ValueError("Il file associato non esiste più.")
        target = str(path)
    else:
        from urllib.parse import urlsplit

        from core.browser_url import normalize_http_url

        target = normalize_http_url(alias["target"])
        parsed = urlsplit(target)
        if parsed.query or parsed.fragment:
            raise ValueError("L'URL associato contiene dati non consentiti.")
    return {**args, field: target}


def _confirmation_turn_fresh(live) -> bool:
    """Ensure text-based confirmation came in a turn strictly after the request."""
    if not hasattr(live, "_user_turn_id"):
        return True
    pending_turn = getattr(live, "_local_pending_turn_id", -1)
    return getattr(live, "_user_turn_id", 0) > pending_turn


def _gate_agent_loop(live, fc, name: str, args: dict, user_confirmed: bool):
    from core.agent_loop import resolve_max_steps
    from core.computer_use import (
        arm_emergency_stop,
        emergency_stop_triggered,
        require_allowed_foreground,
    )

    goal = args.get("goal")
    if not isinstance(goal, str) or not goal.strip():
        return args, _fn_response(fc, {"result": "failed", "reason": "A non-empty goal is required."})
    try:
        max_steps = resolve_max_steps(args.get("max_steps"))
    except (TypeError, ValueError) as exc:
        return args, _fn_response(fc, {"result": "failed", "reason": str(exc)})

    requested_args = {"goal": goal.strip(), "max_steps": max_steps}
    pending = getattr(live, "_local_pending_confirmation", None)
    explicit_confirmation = live._is_explicit_confirmation(getattr(live, "_last_user_text", ""))
    matches_pending = bool(
        pending and pending.get("name") == name and pending.get("args") == requested_args
    )
    if matches_pending and (user_confirmed or (explicit_confirmation and _confirmation_turn_fresh(live))):
        try:
            if emergency_stop_triggered():
                raise RuntimeError("Computer Use was stopped by Ctrl+Alt+Esc.")
            current_window, current_process = require_allowed_foreground()
        except Exception as exc:
            live._local_pending_confirmation = None
            return args, _fn_response(fc, {"result": "cancelled", "reason": str(exc)})
        if (
            current_window != pending.get("window_handle")
            or current_process != pending.get("process_name")
        ):
            live._local_pending_confirmation = None
            return args, _fn_response(
                fc,
                {"result": "cancelled", "reason": "The foreground window changed after approval."},
            )
        live._local_pending_confirmation = None
        return {**requested_args, "_session_approved": True}, None

    if pending and pending.get("name") == name and explicit_confirmation and not matches_pending:
        live._local_pending_confirmation = None
        return args, _fn_response(
            fc,
            {
                "result": "cancelled",
                "reason": (
                    "The goal or action limit changed after approval; "
                    "a new session confirmation is required."
                ),
            },
        )
    try:
        arm_emergency_stop()
        if emergency_stop_triggered():
            raise RuntimeError("Computer Use was stopped by Ctrl+Alt+Esc.")
        window_handle, process_name = require_allowed_foreground()
    except Exception as exc:
        live._local_pending_confirmation = None
        return args, _fn_response(fc, {"result": "failed", "reason": f"Input disabled: {exc}"})

    prompt = (
        f"Obiettivo: {requested_args['goal']}. Procedo con un massimo di "
        f"{max_steps} azioni? Ctrl+Alt+Esc interrompe. Le immagini dello "
        "schermo saranno inviate a Gemini cloud per pianificare le azioni. "
        "Risponda «Sì, procedo»."
    )
    live._local_pending_confirmation = {
        "id": fc.id,
        "name": name,
        "args": requested_args,
        "window_handle": window_handle,
        "process_name": process_name,
    }
    live._local_pending_turn_id = getattr(live, "_user_turn_id", 0)
    return args, _fn_response(
        fc, {"result": "Ask the user for explicit confirmation", "prompt": prompt},
    )


def _gate_terminal_run(live, fc, name: str, args: dict, user_confirmed: bool):
    pending = getattr(live, "_local_pending_confirmation", None)
    if user_confirmed:
        args["confirmed"] = True
        live._local_pending_confirmation = None
        return args, None
    if (
        pending
        and pending.get("name") == name
        and pending.get("args", {}).get("command") == args.get("command")
        and live._is_explicit_confirmation(getattr(live, "_last_user_text", ""))
        and _confirmation_turn_fresh(live)
    ):
        updated = dict(pending["args"])
        updated["confirmed"] = True
        live._local_pending_confirmation = None
        return updated, None
    args.pop("confirmed", None)
    live._local_pending_confirmation = {"id": fc.id, "name": name, "args": args}
    live._local_pending_turn_id = getattr(live, "_user_turn_id", 0)
    return args, _fn_response(
        fc,
        {
            "result": "Ask the user for explicit confirmation",
            "command": args.get("command", ""),
        },
    )


def _authorize_compound_computer_input(
    live, fc, args: dict, requested_args: dict, compound_request: dict,
    arm_emergency_stop, require_allowed_foreground,
):
    try:
        arm_emergency_stop()
        hwnd, process_name = require_allowed_foreground()
    except Exception as exc:
        return args, _fn_response(fc, {"result": f"Input disabled: {exc}"})
    if process_name != compound_request["process_name"]:
        return args, _fn_response(
            fc,
            {
                "result": (
                    f"{compound_request['app_name']} is not the foreground app; "
                    "no input was sent."
                )
            },
        )
    live._local_pending_confirmation = None
    live._computer_input_confirmation_available = False
    return {
        **requested_args,
        "confirmed": True,
        "_expected_window": hwnd,
        "_expected_process": process_name,
    }, None


def _resolve_pending_computer_input(
    live, fc, args: dict, requested_args: dict, pending: dict,
    last_user_text: str, require_allowed_foreground, describe_input_request,
):
    confirm_avail = getattr(live, "_computer_input_confirmation_available", False)
    if not (confirm_avail and pending.get("args") == requested_args and live._is_explicit_confirmation(last_user_text)):
        if confirm_avail:
            live._local_pending_confirmation = None
            live._computer_input_confirmation_available = False
            return args, _fn_response(
                fc,
                {
                    "result": (
                        "The requested input differs from the action the user "
                        "confirmed. No input was performed; ask for confirmation again."
                    ),
                    "action": describe_input_request(requested_args),
                },
            )
        return args, _fn_response(
            fc,
            {
                "result": "Ask the user for explicit confirmation",
                "action": describe_input_request(pending["args"]),
            },
        )

    try:
        hwnd, process_name = require_allowed_foreground()
    except Exception as exc:
        live._local_pending_confirmation = None
        live._computer_input_confirmation_available = False
        return args, _fn_response(fc, {"result": f"Input disabled: {exc}"})
    if hwnd != pending.get("window_handle") or process_name != pending.get("process_name"):
        live._local_pending_confirmation = None
        live._computer_input_confirmation_available = False
        return args, _fn_response(
            fc,
            {
                "result": (
                    "The foreground window changed after the request. "
                    "No input was sent; request the action again."
                )
            },
        )
    updated = dict(pending["args"])
    updated["confirmed"] = True
    updated["_expected_window"] = pending["window_handle"]
    updated["_expected_process"] = pending["process_name"]
    live._local_pending_confirmation = None
    live._computer_input_confirmation_available = False
    return updated, None


def _gate_computer_input(live, fc, name: str, args: dict):
    from core.computer_use import (
        arm_emergency_stop,
        describe_input_request,
        require_allowed_foreground,
        validate_input_request,
    )

    last_user_text = getattr(live, "_last_user_text", "")
    compound_request = live._explicit_app_type_request(last_user_text)
    if compound_request:
        args = {
            "action": "type_text",
            "text": compound_request["text"],
            "confirmed": True,
        }
    requested_args = {
        k: v for k, v in args.items() if k != "confirmed" and not k.startswith("_")
    }
    try:
        validate_input_request(requested_args)
    except (TypeError, ValueError) as exc:
        return args, _fn_response(fc, {"result": f"Invalid input request: {exc}"})

    if compound_request:
        return _authorize_compound_computer_input(
            live, fc, args, requested_args, compound_request,
            arm_emergency_stop, require_allowed_foreground,
        )

    pending = getattr(live, "_local_pending_confirmation", None)
    if pending and pending.get("name") == name:
        return _resolve_pending_computer_input(
            live, fc, args, requested_args, pending,
            last_user_text, require_allowed_foreground, describe_input_request,
        )

    try:
        arm_emergency_stop()
        hwnd, process_name = require_allowed_foreground()
    except Exception as exc:
        return args, _fn_response(fc, {"result": f"Input disabled: {exc}"})
    live._local_pending_confirmation = {
        "id": fc.id,
        "name": name,
        "args": requested_args,
        "window_handle": hwnd,
        "process_name": process_name,
    }
    return args, _fn_response(
        fc,
        {
            "result": "Ask the user for explicit confirmation",
            "action": describe_input_request(requested_args),
        },
    )


def _gate_requires_confirmation(live, fc, name: str, args: dict, user_confirmed: bool):
    requested_args = {k: v for k, v in args.items() if k != "confirmed"}
    pending = getattr(live, "_local_pending_confirmation", None)
    explicit_confirmation = live._is_explicit_confirmation(getattr(live, "_last_user_text", ""))
    matches_pending = bool(
        pending and pending.get("name") == name and pending.get("args") == requested_args
    )
    if user_confirmed:
        if pending and pending.get("name") == name:
            live._local_pending_confirmation = None
        return {**requested_args, "confirmed": True}, None
    if matches_pending and explicit_confirmation and _confirmation_turn_fresh(live) and (
        name != "fix_github_issue"
        or getattr(live, "_user_turn_id", 0) > pending.get("turn_id", 0)
    ):
        live._local_pending_confirmation = None
        return {**requested_args, "confirmed": True}, None

    if pending and pending.get("name") == name and explicit_confirmation:
        live._local_pending_confirmation = None
        return args, _fn_response(
            fc,
            {
                "result": (
                    "The action differs from the one the user approved; "
                    "no action was taken."
                )
            },
        )
    live._local_pending_confirmation = {
        "id": fc.id,
        "name": name,
        "args": requested_args,
        **(
            {"turn_id": getattr(live, "_user_turn_id", 0)}
            if name == "fix_github_issue"
            else {}
        ),
    }
    live._local_pending_turn_id = getattr(live, "_user_turn_id", 0)
    prompt = None
    if name == "open_app_via_terminal":
        prompt = (
            f"Signore, autorizza il comando `{requested_args['command']}`? "
            "Risponda «sì» per procedere o «no» per annullare."
        )
    elif name == "fix_github_issue":
        prompt = (
            f"Signore, sto per aprire una Pull Request sul repository "
            f"{requested_args.get('repo_name', '')}. Confermi?"
        )
    if prompt is not None:
        live.ui.write_log(f"SYS: {prompt}")
        live._hud.push_chat("system", prompt)
    return args, _fn_response(
        fc,
        {
            "result": "Ask the user for explicit confirmation",
            "action": name,
            "parameters": requested_args,
            **({"prompt": prompt} if prompt is not None else {}),
        },
    )


def _gate_file_processor_run(live, fc, name: str, args: dict, user_confirmed: bool):
    if str(args.get("action") or "").strip().lower() != "run":
        return args, None
    raw_path = args.get("file_path") or getattr(live.ui, "current_file", None) or ""
    if not str(raw_path).strip():
        return args, None
    resolved = str(Path(str(raw_path)).expanduser().resolve(strict=False))
    pending = getattr(live, "_local_pending_confirmation", None)
    explicit_confirmation = live._is_explicit_confirmation(getattr(live, "_last_user_text", ""))
    pending_path = (
        str(Path(str(pending.get("args", {}).get("file_path") or "")).expanduser().resolve(strict=False))
        if pending and pending.get("name") == name and pending.get("args", {}).get("file_path")
        else ""
    )
    if pending and pending.get("name") == name:
        if pending_path != resolved and (user_confirmed or explicit_confirmation):
            live._local_pending_confirmation = None
            return args, _fn_response(
                fc,
                {
                    "result": (
                        "Execution blocked: script path changed after approval. "
                        "Ask the user for explicit confirmation again."
                    ),
                    "script": resolved,
                },
            )
        if pending_path == resolved and (user_confirmed or (explicit_confirmation and _confirmation_turn_fresh(live))):
            live._local_pending_confirmation = None
            return {**args, "file_path": resolved, "confirmed": True}, None
        if pending_path == resolved:
            live._local_pending_confirmation = None
            return {**args, "file_path": resolved, "confirmed": True}, None
    # Strip any model-supplied confirmed=True until the user approves this exact script
    clean = {k: v for k, v in args.items() if k != "confirmed"}
    clean["file_path"] = resolved
    live._local_pending_confirmation = {
        "id": fc.id,
        "name": name,
        "args": {"action": "run", "file_path": resolved},
    }
    live._local_pending_turn_id = getattr(live, "_user_turn_id", 0)
    return clean, _fn_response(
        fc,
        {
            "result": "Ask the user for explicit confirmation",
            "script": resolved,
        },
    )


def _gate_dev_agent(live, fc, name: str, args: dict, user_confirmed: bool):
    if not (args.get("confirm_install") or args.get("confirmed")):
        return args, None
    requested = {k: v for k, v in args.items() if k not in {"confirm_install", "confirmed"}}
    pending = getattr(live, "_local_pending_confirmation", None)
    explicit_confirmation = live._is_explicit_confirmation(getattr(live, "_last_user_text", ""))
    matches = bool(pending and pending.get("name") == name and pending.get("args") == requested)
    if user_confirmed or (matches and explicit_confirmation and _confirmation_turn_fresh(live)):
        live._local_pending_confirmation = None
        return {**requested, "confirm_install": True}, None
    live._local_pending_confirmation = {"id": fc.id, "name": name, "args": requested}
    live._local_pending_turn_id = getattr(live, "_user_turn_id", 0)
    return requested, _fn_response(
        fc,
        {
            "result": "Ask the user for explicit confirmation",
            "action": name,
            "parameters": requested,
        },
    )


def _apply_pre_execution_gates(live, fc, name: str, args: dict, user_confirmed: bool):
    from core.passive_reads import is_passive_read

    if is_passive_read(name, args):
        return args, None
    if name == "agent_loop":
        return _gate_agent_loop(live, fc, name, args, user_confirmed)
    if name == "terminal_run":
        return _gate_terminal_run(live, fc, name, args, user_confirmed)
    if name == "computer_input":
        return _gate_computer_input(live, fc, name, args)
    if name == "file_processor":
        return _gate_file_processor_run(live, fc, name, args, user_confirmed)
    if name == "dev_agent":
        return _gate_dev_agent(live, fc, name, args, user_confirmed)
    if name == "open_app_via_terminal":
        from actions.open_app_via_terminal import validated_command

        try:
            args["command"] = validated_command(args.get("command"))
        except ValueError as exc:
            return args, _fn_response(fc, {"result": str(exc)})
    if name == "fix_github_issue":
        from core.devops_agent import _issue_number, _repository

        try:
            _repository(args.get("repo_name"))
            _issue_number(args.get("issue_number"))
        except ValueError as exc:
            return args, _fn_response(fc, {"result": str(exc)})
    if name == "shutdown_jarvis":
        return _gate_requires_confirmation(live, fc, name, args, user_confirmed)
    if live._action_requires_confirmation(name, args):
        from core import confirm as confirm_gate

        registry = getattr(live, "_action_registry", None)
        has_action = getattr(registry, "has", None)
        if (
            os.environ.get("JARVIS_TASK_HUD_APPROVAL", "1") == "1"
            and confirm_gate.keyed_interface_active()
            and callable(has_action)
            and has_action(name)
            and not user_confirmed
            and name not in {
                "open_app_via_terminal",
                "fix_github_issue",
                "shutdown_jarvis",
                "terminal_run",
                "computer_input",
                "agent_loop",
                "file_processor",
                "dev_agent",
            }
        ):
            clean_args = {k: v for k, v in args.items() if k != "confirmed"}
            return clean_args, None
        return _gate_requires_confirmation(live, fc, name, args, user_confirmed)
    return args, None


def _fastpath_response(live, fc, name: str, args: dict):
    main = _main()
    if name == "save_memory":
        category = str(args.get("category", "notes") or "notes")
        key = args.get("key", "")
        value = args.get("value", "")
        if category.strip().lower() in {"rules", "regole", "policy"}:
            return _fn_response(
                fc,
                {
                    "error": (
                        "Modifying security policy via save_memory is forbidden; "
                        "explicit user confirmation is required."
                    )
                },
            )
        sensitive = re.compile(
            r"\b(?:password|passwd|credenzial\w*|token|segreto|secret|"
            r"api[\s_-]*key|duusuu|dusu|dusuu)\b", re.I
        )
        from core.guardrails import redact_sensitive

        if not isinstance(key, str) or not key.strip() or not isinstance(value, str) or not value.strip():
            return _fn_response(fc, {"error": "La memoria richiede una chiave e un valore testuali."})
        if key.casefold().startswith(("target_alias_", "target_intent_")):
            return _fn_response(
                fc, {"error": "Questa chiave è riservata alle associazioni verificate."}
            )
        evidence = f"{category} {key} {getattr(live, '_last_user_text', '')}".replace("_", " ")
        if sensitive.search(evidence) or redact_sensitive(value) != value:
            return _fn_response(
                fc, {"error": "Le credenziali non possono essere salvate nella memoria."}
            )
        main.update_memory({category: {key: {"value": value}}})
        print("[Memory] Saved user fact.")
        if not live.ui.muted:
            live.ui.set_state("LISTENING")
        return _fn_response(fc, {"result": "ok", "silent": True})
    if name == "terminal_run" and live._action_registry.has(name):
        return _fn_response(fc, live._start_terminal_background(args))
    if name == "open_app_via_terminal" and live._action_registry.has(name):
        return _fn_response(fc, live._start_terminal_app_background(args))
    return None


async def _handle_recall_memory(_live, _fc, args, _speak, _cancel_signal):
    return _main().search_memory(args.get("query", ""), limit=8)


async def _handle_search_memory(_live, _fc, args, _speak, _cancel_signal):
    return _main().search_memory(args.get("query", ""), limit=8)


async def _handle_undo(_live, _fc, args, _speak, _cancel_signal):
    main = _main()
    if str(args.get("action", "")).lower().strip() == "list":
        items = main.undo_stack.history()
        return (
            "Things I can undo, most recent first:\n"
            + "\n".join(f"{i+1}. {t}" for i, t in enumerate(items))
        ) if items else "I have not changed anything I can undo yet."
    return await asyncio.get_running_loop().run_in_executor(None, main.undo_stack.undo_last)


async def _handle_open_app(live, _fc, args, _speak, _cancel_signal):
    fn = _main()._lazy("open_app")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, response=None, player=live.ui),
    )
    return r or f"Opened {args.get('app_name')}."


async def _handle_open_website(_live, _fc, args, _speak, _cancel_signal):
    await asyncio.to_thread(_main().open_chrome_url, args.get("url"))
    return "Opened the website in Google Chrome using your default profile."


async def _handle_press_key(live, _fc, args, _speak, _cancel_signal):
    key = live.ui.press_key_in_webview(args.get("key"))
    return f"Requested a {key} key press in the integrated browser."


async def _handle_click_link(live, _fc, args, _speak, _cancel_signal):
    link_text = live.ui.click_link_in_webview(args.get("link_text"))
    return f"Requested click on the visible link '{link_text}'."


async def _handle_browser_control(live, _fc, args, _speak, _cancel_signal):
    fn = _main()._lazy("browser_control")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, player=live.ui),
    )
    return r or "Done."


async def _handle_fables_workflow(live, _fc, args, _speak, _cancel_signal):
    return await asyncio.to_thread(
        _main()._run_fables_workflow_action,
        args,
        getattr(live, "_last_user_text", ""),
    )


async def _handle_read_active_page(live, _fc, args, _speak, _cancel_signal):
    fn = _main()._lazy("read_active_page")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, player=live.ui),
    )
    return r or "Could not read the page."


async def _handle_read_page(live, _fc, args, _speak, _cancel_signal):
    mode = args.get("mode", "page")
    if mode not in _main().PAGE_READ_MODES:
        raise ValueError(f"Unsupported page reader mode: {mode!r}")
    live.ui.read_page_aloud(mode)
    return f"Requested local reading of browser content (mode: {mode})."


async def _handle_stop_reading(live, _fc, _args, _speak, _cancel_signal):
    live.ui.stop_reading()
    return "Requested that the integrated browser page reader stop."


async def _handle_youtube_video(live, _fc, args, _speak, _cancel_signal):
    fn = _main()._lazy("youtube_video")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, response=None, player=live.ui),
    )
    return r or "Done."


def _share_screen_capture(live, args, result):
    """Forward a successful screen_control capture to Gemini Live as the next image."""
    if str((args or {}).get("action") or "capture").strip().casefold() != "capture":
        return result
    try:
        payload = json.loads(result)
    except (TypeError, ValueError):
        return result
    if not isinstance(payload, dict) or not payload.get("ok") or not payload.get("path"):
        return result
    share = getattr(live, "share_screen_capture", None)
    if callable(share) and share(payload["path"]):
        payload["vision"] = (
            "[VISION_ACTIVE] Screenshot captured. Say ONE short sentence in the user's language "
            "that you are looking at their screen; the image arrives in the NEXT message."
        )
        return json.dumps(payload, ensure_ascii=False)
    return result


async def _handle_screen_process(live, _fc, args, _speak, _cancel_signal):
    main = _main()
    now = time.monotonic()
    cooldown = 4.0
    if live._vision_busy or (now - live._vision_last_time) < cooldown:
        wait = max(0, cooldown - (now - live._vision_last_time))
        print(f"[Vision] ⏳ Cooldown active ({wait:.1f}s remaining) — ignoring duplicate call")
        return "Vision is still processing the previous request. I will not call this again."
    live._vision_busy = True
    live._vision_last_time = now
    angle = args.get("angle", "screen").lower()
    user_text = args.get("text", "What do you see?")
    loop = asyncio.get_running_loop()
    try:
        if angle == "camera":
            img_b, mime_t = await loop.run_in_executor(None, main._lazy("_capture_camera"))
            live.ui.start_camera_stream()
            live._vision_cam_active = True
            print(f"[Vision] 📷 Camera: {len(img_b):,} bytes")
            stall = "camera"
        else:
            img_b, mime_t = await loop.run_in_executor(None, main._lazy("_capture_screen"))
            print(f"[Vision] 🖥️  Screen: {len(img_b):,} bytes")
            stall = "screen"
    except Exception:
        live._vision_busy = False
        raise
    live._pending_vision = (img_b, mime_t, user_text, angle)
    return (
        f"[VISION_ACTIVE] {stall.capitalize()} captured. "
        f"Immediately say ONE short natural sentence in the user's own language, "
        f"telling them you are looking at their {stall} right now. "
        f"Do NOT describe or guess content — the actual image arrives in the NEXT message."
    )


async def _handle_accessibility_read_screen(_live, _fc, args, _speak, _cancel_signal):
    ocr_fn = _main().ocr_screen_region
    region_values = [args.get(key) for key in ("x", "y", "width", "height")]
    loop = asyncio.get_running_loop()
    if any(value is not None for value in region_values):
        if not all(isinstance(value, int) and value >= 0 for value in region_values):
            return "For a screen region, provide non-negative integer x, y, width, and height."
        bbox = tuple(region_values)
        res = await loop.run_in_executor(
            None, lambda: ocr_fn(bbox=bbox, language=args.get("language", "ita")),
        )
    else:
        res = await loop.run_in_executor(
            None, lambda: ocr_fn(language=args.get("language", "ita")),
        )
    return res or "No readable text was detected on the screen."


async def _handle_close_camera(live, _fc, _args, _speak, _cancel_signal):
    live.ui.stop_camera_stream()
    return "Camera closed."


async def _handle_computer_settings(live, _fc, args, _speak, _cancel_signal):
    fn = _main()._lazy("computer_settings")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, response=None, player=live.ui),
    )
    return r or "Done."


async def _handle_code_helper(live, _fc, args, speak, cancel_signal):
    fn = _main()._lazy("code_helper")
    r = await asyncio.get_running_loop().run_in_executor(
        None,
        lambda: fn(parameters=args, player=live.ui, speak=speak, cancel_signal=cancel_signal),
    )
    return r or "Done."


async def _handle_dev_agent(live, _fc, args, speak, _cancel_signal):
    fn = _main()._lazy("dev_agent")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, player=live.ui, speak=speak),
    )
    return r or "Done."


async def _handle_simple_agent(attr_name: str, live, args):
    fn = _main()._lazy(attr_name)
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, player=live.ui),
    )
    return r or "Done."


async def _handle_coder_agent(live, _fc, args, _speak, cancel_signal):
    fn = _main()._lazy("coder_action")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, player=live.ui, cancel_signal=cancel_signal),
    )
    return r or "Done."


async def _handle_file_processor(live, _fc, args, speak, _cancel_signal):
    if not args.get("file_path") and live.ui.current_file:
        args["file_path"] = live.ui.current_file
    fn = _main()._lazy("file_processor")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, player=live.ui, speak=speak),
    )
    return r or "Done."


async def _handle_computer_control(live, _fc, args, _speak, _cancel_signal):
    ctrl = _main()._lazy("computer_control")
    loop = asyncio.get_running_loop()
    if os.environ.get("JARVIS_TASK_HUD_APPROVAL", "1") == "1":
        r = await loop.run_in_executor(
            None,
            lambda: live._action_registry.run_external_action(
                "computer_control", args, ctrl, risk_class="write", ctx={"player": live.ui},
            ),
        )
    else:
        r = await loop.run_in_executor(None, lambda: ctrl(parameters=args, player=live.ui))
    return r or "Done."


async def _handle_game_updater(live, _fc, args, speak, _cancel_signal):
    fn = _main()._lazy("game_updater")
    r = await asyncio.get_running_loop().run_in_executor(
        None, lambda: fn(parameters=args, player=live.ui, speak=speak),
    )
    return r or "Done."


async def _handle_system_status(_live, _fc, _args, _speak, _cancel_signal):
    return str(await asyncio.get_running_loop().run_in_executor(None, _main()._lazy("get_system_status")))


async def _handle_manage_monitor(_live, _fc, args, _speak, _cancel_signal):
    main = _main()
    action = args.get("action", "").lower().strip()
    topic = args.get("topic", "").strip()
    if action == "add" and topic:
        return await asyncio.to_thread(main._lazy("add_monitor"), topic)
    if action == "remove" and topic:
        return await asyncio.to_thread(main._lazy("remove_monitor"), topic)
    if action == "list":
        topics = await asyncio.to_thread(main._lazy("list_monitors"))
        return ("Monitoring: " + ", ".join(topics)) if topics else "No topics are being monitored."
    return "Specify action (add/remove/list) and a topic."


async def _handle_shutdown_jarvis(live, _fc, args, _speak, _cancel_signal):
    if not args.get("confirmed"):
        return (
            "Shutdown requires explicit user confirmation before closing JARVIS. "
            "Ask the user to confirm."
        )
    from runtime.live_session import spawn_background_task

    live.ui.write_log("SYS: Shutdown requested.")

    async def _do_shutdown():
        await live._save_session_summary()
        if live.session:
            with suppress(Exception):
                await _main().JarvisLive._send_live(
                    live,
                    "send_client_content",
                    turns={"parts": [{"text": "Say a brief natural goodbye to the user."}]},
                    turn_complete=True,
                )
        await asyncio.sleep(1.5)
        if not live._plugins_stopped_evt.is_set():
            live._plugins_stopped_evt.set()
            with suppress(Exception):
                live._plugin_registry.stop_all(timeout=5.0)
        shutdown_evt = getattr(live, "_shutdown_event", None)
        if shutdown_evt is not None:
            shutdown_evt.set()
        quit_fn = getattr(live.ui, "quit", None) or getattr(live.ui, "close", None)
        if callable(quit_fn):
            with suppress(Exception):
                quit_fn()

    spawn_background_task(live, _do_shutdown(), name="jarvis-shutdown")
    return "Done."


_BUILTIN_HANDLERS = {
    "recall_memory": _handle_recall_memory,
    "search_memory": _handle_search_memory,
    "undo": _handle_undo,
    "open_app": _handle_open_app,
    "open_website": _handle_open_website,
    "press_key": _handle_press_key,
    "click_link": _handle_click_link,
    "browser_control": _handle_browser_control,
    "fables_workflow": _handle_fables_workflow,
    "read_active_page": _handle_read_active_page,
    "read_page": _handle_read_page,
    "stop_reading": _handle_stop_reading,
    "youtube_video": _handle_youtube_video,
    "screen_process": _handle_screen_process,
    "accessibility_read_screen": _handle_accessibility_read_screen,
    "close_camera": _handle_close_camera,
    "computer_settings": _handle_computer_settings,
    "code_helper": _handle_code_helper,
    "dev_agent": _handle_dev_agent,
    "supervisor_agent": lambda live, fc, a, s, c: _handle_simple_agent("supervisor_action", live, a),
    "research_agent": lambda live, fc, a, s, c: _handle_simple_agent("research_action", live, a),
    "coder_agent": _handle_coder_agent,
    "debugger_agent": lambda live, fc, a, s, c: _handle_simple_agent("debugger_action", live, a),
    "web_search": lambda live, fc, a, s, c: _handle_simple_agent("web_search_action", live, a),
    "file_processor": _handle_file_processor,
    "computer_control": _handle_computer_control,
    "game_updater": _handle_game_updater,
    "system_status": _handle_system_status,
    "manage_monitor": _handle_manage_monitor,
    "shutdown_jarvis": _handle_shutdown_jarvis,
}

_ORCHESTRATOR_TOOLS = frozenset({
    "delegate_task",
    "list_tasks",
    "cancel_task",
    "get_task_result",
})


async def _dispatch_registry_action(live, fc, name: str, args: dict, speak, cancel_signal, task_id):
    main = _main()

    def run_action():
        ctx = {
            "player": live.ui,
            "speak": speak,
            "show_private_local": live.show_private_local,
            "focus_mode_controller": getattr(live, "_focus_mode_controller", None),
            "response": None,
            "session_memory": None,
            "user_text": getattr(live, "_last_user_text", ""),
            "terminal_agent": getattr(live, "_terminal_agent", None),
            "browser_automation_client": getattr(live, "_browser_automation", None),
            "computer_agent": getattr(live, "_computer_agent", None),
            "computer_loop": getattr(live, "_computer_loop", None),
            "chat_orchestrator": getattr(live, "_chat_orchestrator", None),
            "harness_runtime": getattr(live, "_harness_runtime", None),
            "cancel_signal": cancel_signal,
            "task_id": task_id,
            "step_id": str(getattr(fc, "id", "0")),
        }
        if name == "organize_chat":
            ctx["conversation_history"] = list(getattr(live, "_session_log", [])[-40:])
            ctx["conversation_summarizer"] = live._summarize_chat_text
        if name == "generate_3d_model":
            from core import task_runner

            runner = task_runner.get_runner()
            if runner:
                tracked_result = runner.run_direct(name, args)
                if tracked_result is not None:
                    return tracked_result
        registry_args = (
            {**args, "confirmed": True}
            if main.JarvisLive._process_hud_confirmation_delegated(live, name)
            else args
        )
        return live._action_registry.run(name, registry_args, ctx=ctx)

    def confirm_missing_dependency(package: str) -> bool:
        confirm = getattr(live.ui, "confirm_dependency_install", None)
        if not callable(confirm):
            raise RuntimeError(
                "La UI non può richiedere conferma per installare una dipendenza mancante."
            )
        return confirm(package)

    def tracked_run_action():
        live._change_tool_activity(1)
        try:
            return main.run_with_missing_dependency_retry(
                run_action,
                confirm_missing_dependency,
                main.BASE_DIR / "requirements.txt",
            )
        finally:
            live._change_tool_activity(-1)

    result = await asyncio.get_running_loop().run_in_executor(None, tracked_run_action)
    if name == "save_preference":
        main.JarvisLive._notify_personality_changed(live)
    return result


def _finalize_tool_result(live, name: str, args: dict, result, local_mode: bool) -> None:
    if isinstance(result, str):
        live._observe_pattern_tool_result(name, args, result)
    if (
        name in {"organize_chat", "diagnostic_report", "read_chromium_errors"}
        and not local_mode
        and isinstance(result, str)
    ):
        live._hud.push_chat("assistant", result)
    if name == "web_search" and args.get("structured") and isinstance(result, str):
        try:
            data = json.loads(result)
            if not isinstance(data, dict) or not isinstance(data.get("results"), list):
                raise ValueError("Invalid structured search results")
            from actions.web_search import format_verifiable_sources, normalize_search_results

            sources = normalize_search_results("", data["results"])["results"]
            links = format_verifiable_sources(sources)
            if links:
                live._hud.push_chat(
                    "assistant",
                    "Risultati della ricerca: verifica quale sia la fonte ufficiale.\n\n" + links,
                )
        except (ValueError, TypeError) as exc:
            logging.getLogger(__name__).warning("Cannot display search links: %s", exc)
    if name == "terminal_run" and isinstance(result, dict):
        terminal_output = "\n".join(
            value.strip()
            for value in (result.get("stdout", ""), result.get("stderr", ""))
            if isinstance(value, str) and value.strip()
        )
        if terminal_output:
            live.ui.write_log(f"TERM: {terminal_output}")
    if not live.ui.muted:
        live.ui.set_state("LISTENING")


_NEVER_AUTO_TOOLS = frozenset({"shutdown_jarvis", "fix_github_issue", "computer_input", "agent_loop"})


async def execute_tool_impl(
    live,
    fc,
    *,
    user_confirmed: bool = False,
    task_id: str | None = None,
):
    cancel_signal, early_error = _guard_correlation_and_policy(live, fc, task_id)
    if early_error is not None:
        return early_error

    name = fc.name
    args = dict(fc.args or {})
    try:
        args = _resolve_target_aliases(name, args, getattr(live, "_last_user_text", ""))
    except (OSError, ValueError, PermissionError) as exc:
        return _fn_response(fc, {"error": f"Associazione non utilizzabile: {exc}"})
    local_mode = getattr(getattr(live, "_brain_router", None), "backend", None) == "local"
    speak = (
        (lambda text: live.ui.write_log(f"{live._asst_name}: {text}"))
        if local_mode
        else live.speak
    )

    blocked = _log_and_route(live, fc, name, args)
    if blocked is not None:
        return blocked

    from core import confirm as _confirm_gate

    if _confirm_gate.auto_approve_enabled() and name not in _NEVER_AUTO_TOOLS:
        user_confirmed = True

    args, gate_response = _apply_pre_execution_gates(live, fc, name, args, user_confirmed)
    if gate_response is not None:
        return gate_response

    fast_resp = _fastpath_response(live, fc, name, args)
    if fast_resp is not None:
        return fast_resp

    from core.tool_router import is_link_search_request

    if name == "web_search" and is_link_search_request(getattr(live, "_last_user_text", "")):
        args = {**args, "mode": "search", "structured": True}

    result = "Done."
    ok = True
    t0 = time.perf_counter()
    try:
        if name in _ORCHESTRATOR_TOOLS:
            result = await live._task_orchestrator.handle_tool(name, args)
        elif live._action_registry.has(name):
            result = await _dispatch_registry_action(
                live, fc, name, args, speak, cancel_signal, task_id,
            )
        elif name in _BUILTIN_HANDLERS:
            result = await _BUILTIN_HANDLERS[name](live, fc, args, speak, cancel_signal)
        elif live._plugin_registry.has(name):
            r = await asyncio.get_running_loop().run_in_executor(
                None,
                lambda: live._plugin_registry.run(
                    name, args, player=live.ui, session_memory=None,
                ),
            )
            result = r or "Done."
            if name == "screen_control":
                result = _share_screen_capture(live, args, result)
    except Exception as exc:
        ok = False
        logging.getLogger("main").debug("Tool %s execution failed: %s", name, exc)
        result = f"Tool '{name}' failed: {exc}"
        traceback.print_exc()
        if local_mode:
            live.ui.write_log(f"ERR: {name} — {str(exc)[:120]}")
        else:
            live.speak_error(name, exc)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if ok and isinstance(result, str) and (
        result.startswith(f"Tool '{name}' failed:")
        or result.startswith(f"Sir, the '{name}' plugin failed:")
        or result.startswith("Unknown tool:")
    ):
        ok = False

    canonical_key = name
    neural_registry = getattr(live, "_neural_registry", None)
    if neural_registry is not None and hasattr(neural_registry, "get"):
        with suppress(Exception):
            mf = neural_registry.get(name)
            if mf is not None:
                canonical_key = mf.tool_key or mf.name
                prefetched = getattr(neural_registry, "_prefetched_names", None)
                used_after = getattr(neural_registry, "_used_after_prefetch", None)
                if (
                    isinstance(prefetched, set)
                    and isinstance(used_after, set)
                    and canonical_key in prefetched
                ):
                    used_after.add(canonical_key)
    with suppress(Exception):
        from kernel.metrics import get_kernel_metrics

        km = get_kernel_metrics()
        km.mark_prefetch_used(canonical_key)
        if canonical_key != name:
            km.mark_prefetch_used(name)

    neural_router = getattr(live, "_neural_router", None)
    if neural_router is not None and hasattr(neural_router, "record_outcome"):
        with suppress(Exception):
            last_user_text = str(getattr(live, "_last_user_text", "") or "")
            neural_router.record_outcome(
                canonical_key,
                success=ok,
                query=last_user_text,
                latency_ms=elapsed_ms,
            )

    _finalize_tool_result(live, name, args, result, local_mode)
    main = _main()
    main._live_log(f"[JARVIS] 📤 {name} → {main._tool_result_for_log(name, result)}")
    model_result = _wrap_untrusted_result(name, result, args)
    response = (
        model_result
        if name == "terminal_run" and isinstance(model_result, dict)
        else {"result": model_result}
    )
    return _fn_response(fc, response)
