"""Read print data from BambuStudio project files (.3mf), entirely offline."""

import json
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

CONFIG_PATH = Path.home() / "Library/Application Support/BambuStudio/BambuStudio.conf"


@dataclass
class Filament:
    type: str
    color: str
    grams: float
    cost: float


@dataclass
class PrintJob:
    name: str
    printer: str
    layer_height_mm: float
    infill: str
    sliced: bool
    seconds: int = 0
    filaments: List[Filament] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)

    @property
    def grams(self) -> float:
        return round(sum(f.grams for f in self.filaments), 2)

    @property
    def cost(self) -> float:
        return round(sum(f.cost for f in self.filaments), 2)


def recent_projects() -> List[Path]:
    """Recently opened .3mf projects that still exist. Reads only the recents list,
    never other settings (the config also holds the printer's access code)."""
    recents = json.loads(CONFIG_PATH.read_text()).get("recent_projects", {})
    paths = (Path(p) for p in recents.values())
    return [p for p in paths if p.suffix == ".3mf" and p.exists()]


def find_project(query: str) -> Optional[Path]:
    """Resolve a full path or a partial name like 'ball joint'."""
    if Path(query).expanduser().exists():
        return Path(query).expanduser()
    words = query.lower().replace("_", " ").split()
    for path in recent_projects():
        name = path.stem.lower().replace("_", " ")
        if all(w in name for w in words):
            return path
    return None


def read_project(path: Path) -> PrintJob:
    with zipfile.ZipFile(path) as z:
        settings = json.loads(z.read("Metadata/project_settings.config"))
        has_slice = "Metadata/slice_info.config" in z.namelist()
        slice_info = ET.fromstring(z.read("Metadata/slice_info.config")) if has_slice else ET.Element("config")

    job = PrintJob(
        name=path.stem,
        printer=settings.get("printer_model", "unknown"),
        layer_height_mm=float(settings.get("layer_height", 0)),
        infill=settings.get("sparse_infill_density", "unknown"),
        sliced=False,
    )
    prices = [float(p) for p in settings.get("filament_cost", [])]

    for plate in slice_info.iter("plate"):
        meta = {m.get("key"): m.get("value") for m in plate.iter("metadata")}
        job.sliced = True
        job.seconds += int(meta.get("prediction", 0))
        for f in plate.iter("filament"):
            grams = float(f.get("used_g", 0))
            price_per_kg = prices[int(f.get("id")) - 1] if prices else 0.0
            job.filaments.append(Filament(f.get("type"), f.get("color"), grams, grams / 1000 * price_per_kg))
        job.warnings += [w.get("msg", "").replace("_", " ") for w in plate.iter("warning")]

    return job
