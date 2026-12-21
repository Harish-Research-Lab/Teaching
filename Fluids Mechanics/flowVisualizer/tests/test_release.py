"""Check the flow calculation and first screen before publishing the app."""

from pathlib import Path
import unittest

import numpy as np
from streamlit.testing.v1 import AppTest

from stream_functions import calculate_stream_function, calculate_velocity_field


class FlowVisualizerTests(unittest.TestCase):
    def test_uniform_flow_has_the_prescribed_velocity(self):
        grid = np.array([-1.0, -0.5, 0.0, 0.5, 1.0])
        x, y = np.meshgrid(grid, grid)
        psi = calculate_stream_function(x, y, "Uniform Flow", {"U": 2.0})
        np.testing.assert_allclose(psi[:, 0], [-2.0, -1.0, 0.0, 1.0, 2.0])

        u, v = calculate_velocity_field(x, y, psi, h=0.5)
        # Central differences are defined on the interior of this grid.
        np.testing.assert_allclose(u[1:-1, 1:-1], 2.0)
        np.testing.assert_allclose(v[1:-1, 1:-1], 0.0)

    def test_initial_screen_renders_uniform_flow(self):
        entry_point = Path(__file__).resolve().parents[1] / "main.py"
        app = AppTest.from_file(str(entry_point), default_timeout=30).run()

        self.assertEqual([item.value for item in app.exception], [])
        self.assertEqual([item.value for item in app.error], [])
        self.assertEqual(app.title[0].value, "Flow Visualizer")
        self.assertEqual(app.selectbox[0].value, "Uniform Flow")
        self.assertIn("Governing Equations", [item.value for item in app.subheader])
