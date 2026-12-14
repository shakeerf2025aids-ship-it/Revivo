import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.fea_tetrahedral_service import _read_msh2_tetrahedra, _scaled_jacobians


class TetrahedralMeshParserTests(unittest.TestCase):
    def test_reads_linear_tetrahedra_and_ignores_surface_elements(self):
        content = """$MeshFormat
2.2 0 8
$EndMeshFormat
$Nodes
4
1 0 0 0
2 1 0 0
3 0 1 0
4 0 0 1
$EndNodes
$Elements
2
1 2 0 1 2 3
2 4 0 1 2 3 4
$EndElements
"""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.msh"
            path.write_text(content, encoding="utf-8")
            points, cells = _read_msh2_tetrahedra(path)
        self.assertEqual(points.shape, (4, 3))
        self.assertEqual(cells.shape, (1, 4))
        self.assertEqual(set(cells[0]), {0, 1, 2, 3})

    def test_scaled_jacobian_flags_inverted_tetrahedron(self):
        points = np.asarray([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
        positive = _scaled_jacobians(points, np.asarray([[0, 1, 2, 3]]))
        inverted = _scaled_jacobians(points, np.asarray([[0, 2, 1, 3]]))
        self.assertGreater(positive[0], 0)
        self.assertLess(inverted[0], 0)


if __name__ == "__main__":
    unittest.main()
