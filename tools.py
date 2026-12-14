"""Tools the model can call. Each is registered once with @tool, which also
builds the JSON schema the model sees."""

import inspect
import json
from datetime import datetime, timedelta
from typing import Callable, Dict, List

import bambu

REGISTRY: Dict[str, Callable] = {}
SCHEMAS: List[dict] = []


def tool(description: str, **params: str):
    """Register a function as a tool. `params` maps each argument to its description."""
    def register(fn: Callable) -> Callable:
        signature = inspect.signature(fn)
        REGISTRY[fn.__name__] = fn
        SCHEMAS.append({
            "type": "function",
            "function": {
                "name": fn.__name__,
                "description": description,
                "parameters": {
                    "type": "object",
                    "properties": {name: {"type": "string", "description": desc} for name, desc in params.items()},
                    "required": [n for n, p in signature.parameters.items() if p.default is p.empty],
                },
            },
        })
        return fn
    return register


def run_tool(name: str, raw_args: str) -> str:
    """Execute a tool call. Failures are returned as text so the model can recover."""
    if name not in REGISTRY:
        return f"Error: unknown tool '{name}'"
    try:
        result = REGISTRY[name](**json.loads(raw_args or "{}"))
    except Exception as e:
        return f"Error: {type(e).__name__}: {e}"
    return result if isinstance(result, str) else json.dumps(result)


def _duration(minutes: int) -> str:
    return "{}h {}m".format(*divmod(minutes, 60))


def _parse_start(start_time: str) -> datetime:
    now = datetime.now().replace(second=0, microsecond=0)
    if not start_time:
        return now
    start = datetime.combine(now.date(), datetime.strptime(start_time, "%H:%M").time())
    return start if start >= now else start + timedelta(days=1)


@tool("Get the current local date and time.")
def get_current_time() -> str:
    return datetime.now().strftime("%A %Y-%m-%d %H:%M")


@tool("List the user's 3D print projects and whether each is sliced.")
def list_recent_prints() -> list:
    return [{"name": bambu.project_name(p), "sliced": bambu.read_project(p).sliced} for p in bambu.list_projects()]


@tool(
    "Read a 3D print project: print time, filament used, cost, printer, settings and slicer "
    "warnings. Also computes when the print would finish.",
    project="Project name (partial is fine, e.g. 'ball joint') or file path.",
    start_time="Optional start time as HH:MM (24h). Defaults to now.",
)
def read_print_file(project: str, start_time: str = "") -> dict:
    path = bambu.find_project(project)
    if path is None:
        return {"error": f"No project matching '{project}'. Call list_recent_prints to see options."}
    job = bambu.read_project(path)
    summary = {
        "name": job.name,
        "printer": job.printer,
        "layer_height_mm": job.layer_height_mm,
        "infill": job.infill,
        "sliced": job.sliced,
    }
    if not job.sliced:
        summary["note"] = ("No slice data: in BambuStudio, slice it, then File > Export > "
                           "Export plate sliced file (.gcode.3mf) to get time and cost.")
        return summary

    start = _parse_start(start_time)
    minutes = round(job.seconds / 60)
    return {
        **summary,
        "print_time": _duration(minutes),
        "starts": start.strftime("%a %H:%M"),
        "finishes": (start + timedelta(minutes=minutes)).strftime("%a %H:%M"),
        "filament_grams": job.grams,
        "filament_cost": job.cost,
        "materials": [f"{f.type} ({f.color})" for f in job.filaments],
        "slicer_warnings": job.warnings,
    }
