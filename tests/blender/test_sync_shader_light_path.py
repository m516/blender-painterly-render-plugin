"""The Light Path row (V1X-LIGHTPATH, SPEC §6 "Path state", ruling R2).

The row transcribes LightPathNode's NODE_DEFINE (scene/shader_nodes.cpp:4392-4412): no input and the
fifteen outputs, in Cycles' order. Every output is exact under the path state a node graph sees, so
the row has no UNPROVIDED_OUTPUTS entry. The Geometry Backfacing output compiles to the same
NODE_LIGHT_PATH but reads SD_BACKFACING, which Painterly never sets, so its entry stays.
"""

from __future__ import annotations

import re
from pathlib import Path

from painterly.sync.shader.node_table import NODE_TABLE, UNPROVIDED_OUTPUTS

REPO = Path(__file__).resolve().parents[2]
NODE_DEFINE = (
    REPO
    / "third_party"
    / "cycles"
    / "fragments"
    / "scene"
    / "shader_nodes_cpp"
    / "node_define"
    / "LightPathNode.inc"
)
OUTPUT_RE = re.compile(r'SOCKET_OUT_FLOAT\(\w+, "([^"]+)"\)')

EXPECTED_OUTPUTS = (
    "Is Camera Ray",
    "Is Shadow Ray",
    "Is Diffuse Ray",
    "Is Glossy Ray",
    "Is Singular Ray",
    "Is Reflection Ray",
    "Is Transmission Ray",
    "Is Volume Scatter Ray",
    "Ray Length",
    "Ray Depth",
    "Diffuse Depth",
    "Glossy Depth",
    "Transparent Depth",
    "Transmission Depth",
    "Portal Depth",
)


def test_the_row_is_the_vendored_light_path_definition() -> None:
    """The row names the vendored class's outputs, in its order, and no input."""
    row = NODE_TABLE["ShaderNodeLightPath"]
    assert row.cycles_type == "light_path"
    assert row.inputs == ()
    assert row.outputs == EXPECTED_OUTPUTS
    vendored = tuple(OUTPUT_RE.findall(NODE_DEFINE.read_text(encoding="utf-8")))
    assert vendored == EXPECTED_OUTPUTS


def test_no_light_path_output_is_unprovided() -> None:
    """Every output of the row is exact (R2): none has an UNPROVIDED_OUTPUTS entry."""
    assert [key for key in UNPROVIDED_OUTPUTS if key[0] == "ShaderNodeLightPath"] == []


def test_geometry_backfacing_stays_unprovided_and_names_the_flag() -> None:
    """Geometry Backfacing compiles to NODE_LIGHT_PATH and reads SD_BACKFACING: still dropped."""
    reason = UNPROVIDED_OUTPUTS[("ShaderNodeNewGeometry", "Backfacing")]
    assert "SD_BACKFACING" in reason
    assert "NODE_LIGHT_PATH" in reason
