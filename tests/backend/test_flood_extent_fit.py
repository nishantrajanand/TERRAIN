"""Display simplification must cover every wet cell within the budget."""
import random

import pytest

from app.disaster.flood.schemas import FloodExtentCell
from app.disaster.flood.service import _fit_extent


def _cells(points):
    return [FloodExtentCell(row=r, col=c, south=r, west=c, north=r + 1, east=c + 1, elevation_m=1.0,
                            depth_m=d, category="shallow") for r, c, d in points]


def _covered(shape, cell):
    return shape.south <= cell.south and shape.north >= cell.north and shape.west <= cell.west and shape.east >= cell.east


@pytest.mark.parametrize("count", [0, 5, 100])
def test_at_or_under_limit_is_unchanged(count):
    cells = _cells((0, i, 0.2) for i in range(count))
    assert _fit_extent(cells, 100) == (cells, 1)


@pytest.mark.parametrize("points", [
    [(r, c, 2.0) for r in range(60) for c in range(60)],  # dense
    [(r, c, random.Random(r * 99 + c).choice([0.1, 0.6, 3.0])) for r in range(0, 90, 3) for c in range(0, 90, 2)],
])
def test_over_limit_covers_every_cell(points):
    cells = _cells(points)
    shapes, _ = _fit_extent(cells, 100)
    assert len(shapes) <= 100
    assert sum(s.cell_count for s in shapes) == len(cells)
    assert all(any(_covered(s, c) for s in shapes) for c in cells)
