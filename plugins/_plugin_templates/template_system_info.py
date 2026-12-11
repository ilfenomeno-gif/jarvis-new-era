"""Template: system information (CPU, RAM, network).

Sandboxed plugins cannot import psutil or os; with ``host_info`` set the loader injects a snapshot as
``parameters["_system"]`` and this plugin only formats it.
"""
PLUGIN = {
    "name": "@@NAME@@",
    "description": "@@DESCRIPTION@@",
    "version": "@@VERSION@@",
    "host_info": True,
    "example": {"selftest": True},
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "metric": {"type": "STRING", "description": "cpu, ram, disk, network or all (default)."},
        },
    },
}

SAMPLE = {"cpu_percent": 12.0, "cpu_count": 8, "ram_total_gb": 16.0, "ram_available_gb": 8.0, "ram_percent": 50.0,
          "disk_total_gb": 500.0, "disk_free_gb": 200.0, "disk_percent": 60.0, "net_sent_mb": 1.0, "net_recv_mb": 2.0}


def _format(system, metric):
    if system.get("error"):
        return f"Error: system metrics unavailable ({system['error']})."
    parts = {
        "cpu": f"CPU {system.get('cpu_percent')}% on {system.get('cpu_count')} logical cores",
        "ram": f"RAM {system.get('ram_percent')}% used, {system.get('ram_available_gb')} of {system.get('ram_total_gb')} GB free",
        "disk": f"Disk {system.get('disk_percent')}% used, {system.get('disk_free_gb')} of {system.get('disk_total_gb')} GB free",
        "network": f"Network sent {system.get('net_sent_mb')} MB, received {system.get('net_recv_mb')} MB",
    }
    if metric in parts:
        return parts[metric]
    return "; ".join(parts.values())


def run(parameters):
    parameters = parameters or {}
    if parameters.get("selftest"):
        return "OK: selftest passed" if "RAM" in _format(SAMPLE, "all") else "Error: selftest failed"
    system = parameters.get("_system")
    if not isinstance(system, dict):
        return "Error: no host snapshot was provided."
    return _format(system, str(parameters.get("metric", "all")).lower())
