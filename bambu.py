"""Read print data from BambuStudio project files (.3mf), entirely offline."""

import json
import os
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

CONFIG_PATH = Path.home() / "Library/Application Support/BambuStudio/BambuStudio.conf"
SAMPLES_DIR = Path(__file__).parent / "samples"
PRINTS_DIR = os.getenv("PRINTS_DIR")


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


def project_name(path: Path) -> str:
    return path.name.removesuffix(".3mf").removesuffix(".gcode")


def list_projects() -> List[Path]:
    """Projects from $PRINTS_DIR if set, else BambuStudio's recent projects, else the bundled samples.
    From BambuStudio's config only the recents list is read (it also holds the printer's access code)."""
    if PRINTS_DIR:
        return sorted(Path(PRINTS_DIR).expanduser().glob("*.3mf"))
    if CONFIG_PATH.exists():
        recents = json.loads(CONFIG_PATH.read_text()).get("recent_projects", {})
        return [p for p in map(Path, recents.values()) if p.suffix == ".3mf" and p.exists()]
    return sorted(SAMPLES_DIR.glob("*.3mf"))


def find_project(query: str) -> Optional[Path]:
    """Resolve a full path or a partial name like 'ball joint'."""
    if Path(query).expanduser().exists():
        return Path(query).expanduser()
    normalize = lambda s: s.lower().replace("_", " ").replace("-", " ")
    words = normalize(query).split()
    matches = [p for p in list_projects() if all(w in normalize(project_name(p)) for w in words)]
    return min(matches, key=lambda p: len(project_name(p)), default=None)


def read_project(path: Path) -> PrintJob:
    with zipfile.ZipFile(path) as z:
        settings = json.loads(z.read("Metadata/project_settings.config"))
        has_slice = "Metadata/slice_info.config" in z.namelist()
        slice_info = ET.fromstring(z.read("Metadata/slice_info.config")) if has_slice else ET.Element("config")

    job = PrintJob(
        name=project_name(path),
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

    job.warnings = list(dict.fromkeys(job.warnings))
    return job
