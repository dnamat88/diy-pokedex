from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from PIL import Image, ImageChops

from pokedex import config as config_module
from pokedex.config import Config, PathsConfig
from pokedex.dex import Dex
from tests.dex_fixtures import seed_dex
from tests.fakes import FakePorts

ROOT = Path(__file__).parent.parent
GOLDENS = Path(__file__).parent / "goldens"


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-goldens",
        action="store_true",
        help="rewrite golden PNGs from the current rendering instead of comparing",
    )


type Golden = Callable[[Image.Image, str], None]


@pytest.fixture
def golden(request: pytest.FixtureRequest, tmp_path: Path) -> Golden:
    """Compare an image to ``tests/goldens/<name>.png`` pixel by pixel."""
    update = request.config.getoption("--update-goldens")

    def check(image: Image.Image, name: str) -> None:
        path = GOLDENS / f"{name}.png"
        if update:
            path.parent.mkdir(exist_ok=True)
            image.save(path)
            return
        if not path.exists():
            pytest.fail(f"no golden {path.name}; run pytest --update-goldens and review the PNG")
        expected = Image.open(path).convert("RGB")
        if image.size != expected.size or ImageChops.difference(image, expected).getbbox():
            actual = tmp_path / f"{name}.actual.png"
            image.save(actual)
            pytest.fail(
                f"screen differs from golden {path.name}; actual saved to {actual}. "
                "If the change is intended, run pytest --update-goldens."
            )

    return check


@pytest.fixture
def config(tmp_path: Path) -> Config:
    """``config.example.toml``, with the data directory moved to a throwaway one."""
    loaded = config_module.load(ROOT / "config.example.toml")
    return replace(loaded, paths=PathsConfig(data_dir=tmp_path / "data"))


@pytest.fixture
def fakes() -> FakePorts:
    return FakePorts()


@pytest.fixture
def dex(tmp_path: Path) -> Dex:
    """A Dex seeded with invented fixtures, in a throwaway data directory."""
    return seed_dex(tmp_path / "data")
