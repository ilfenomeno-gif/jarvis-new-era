"""Opt-in GitHub issue repair."""
from actions._multi_agent import progress, require_enabled
from core.cancel_signal import CommandCancelled

FEATURE_FLAG = "JARVIS_MULTI_AGENT"


def fix_github_issue(parameters: dict, player=None, cancel_signal=None) -> str:
    require_enabled()
    if parameters.get("confirmed") is not True:
        raise PermissionError("È necessaria la conferma esplicita prima di aprire la pull request.")
    from core.devops_agent import DevOpsAgent, _issue_number, _repository

    repo = _repository(parameters.get("repo_name"))
    number = _issue_number(parameters.get("issue_number"))
    progress_callback = lambda message: progress(player, message)
    try:
        agent = DevOpsAgent()
        if cancel_signal is None:
            link = agent.fix_issue(repo, number, progress=progress_callback)
        else:
            link = agent.fix_issue(
                repo,
                number,
                progress=progress_callback,
                cancel_signal=cancel_signal,
            )
    except CommandCancelled:
        return "Correzione DevOps annullata per timeout."
    return f"Ho aperto la Pull Request per la issue {number}. Ecco il link: {link}"


TOOL = {
    "name": "fix_github_issue",
    "description": (
        "Corregge una issue GitHub e apre una pull request dopo conferma esplicita "
        "dell'utente; richiede un repository owner/repository e un numero di issue."
    ),
    "risk_class": "destructive",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "repo_name": {"type": "STRING", "description": "Repository GitHub owner/repository."},
            "issue_number": {"type": "INTEGER", "description": "Numero della issue."},
        },
        "required": ["repo_name", "issue_number"],
    },
    "handler": fix_github_issue,
}
