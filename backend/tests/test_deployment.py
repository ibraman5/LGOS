"""Keep Vercel and Docker/local runtime dependency declarations consistent."""

import tomllib
from pathlib import Path


def test_vercel_runtime_dependencies_match_requirements():
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text())["project"]
    requirements = {
        line.strip()
        for line in (root / "requirements.txt").read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert requirements
    assert set(project.get("dependencies", [])) == requirements
