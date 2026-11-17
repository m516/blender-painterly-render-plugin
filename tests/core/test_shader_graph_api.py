"""The shader-graph API of Scene (card M6b B6): Scene.add_shader and Scene.add_node_material.

Each test names the mutation that makes it fail, in its docstring. Every comparison is exact:
renders are compared with np.array_equal, and no tolerance appears.

The render test renders a graph built here in Python and the constant material that is its
equivalent. The graph is Math (multiply, 0.5 x 0.5) into Emission (Color 1, 1, 1), so the emitted
radiance is 0.25 in every channel; the constant equivalent is that emission on a black diffuse lobe.
Both factors and the product are powers of two, so float32 holds them exactly. The C++ twin is
src/test/test_shader_api.cpp, which builds the same graph with Cycles' own calls and checks the same
constant equivalent, so the two tests together give BRIEF.md:207's bit-for-bit claim.
"""

from collections.abc import Callable

import _painterly
import numpy as np
import pytest

# The image side of every render, in pixels (one pass, one thread).
SIDE = 8
# The plane z = -4 that the smallpaint camera's primary rays reach at every pixel.
PLANE_D = 4.0
# Emission of the constant equivalent: (1, 1, 1) times the Math product 0.5 * 0.5 = 0.25.
EMISSION = (0.25, 0.25, 0.25)

# The graph of the C++ twin (card M6b B6 step 5): the same nodes and links.
NODES = [
    ("math", {"math_type": "multiply", "use_clamp": False}, {"Value1": 0.5, "Value2": 0.5}),
    ("emission", {}, {"Color": (1.0, 1.0, 1.0)}),
]
LINKS = [(0, "Value", 1, "Strength"), (1, "Emission", -1, "Surface")]


def _scene(build_material: Callable[[_painterly.Scene], int]) -> _painterly.Scene:
    """A SIDE x SIDE smallpaint camera and one plane at z = -4 of the material `build_material`
    makes in the same scene (material indices belong to the scene that made them)."""
    scene = _painterly.Scene()
    material = build_material(scene)
    scene.add_plane((0.0, 0.0, 1.0), PLANE_D, material, -1)
    scene.set_camera_smallpaint(SIDE, SIDE)
    return scene


def _render(scene: _painterly.Scene) -> tuple[np.ndarray, np.ndarray]:
    """One pass of `scene` on one thread: the (H, W, 3) film sums and the (H, W) K counts."""
    session = _painterly.Session(scene, 1)
    session.start(1, 1)
    assert session.wait() is True, session.progress()
    assert session.progress()["state"] == "done", session.progress()
    return session.combined(), session.k_consumed()


def test_a_python_graph_renders_bit_identically_to_its_constant_equivalent() -> None:
    """The node material's render equals the constant equivalent's, film and K counts alike.

    Mutation: a Math operand changed (0.5 -> 0.25 in Value2), or an emission of (0.5, 0.5, 0.5) on
    the constant side, changes the film and fails the array comparison.
    """
    node = _scene(lambda scene: scene.add_node_material(scene.add_shader(NODES, LINKS)))
    constant = _scene(
        lambda scene: scene.add_material([("diffuse", (0.0, 0.0, 0.0), 0.0)], emission=EMISSION)
    )
    node_combined, node_k = _render(node)
    constant_combined, constant_k = _render(constant)
    # Premise: the scene renders something, so the equality is not vacuous.
    assert node_combined.sum() > 0.0
    assert np.array_equal(node_combined, constant_combined)
    assert np.array_equal(node_k, constant_k)


def test_add_shader_returns_dense_indices() -> None:
    """Three add_shader calls return 0, 1, 2.

    Mutation: returning a constant 0 from add_shader fails the second and third checks.
    """
    scene = _painterly.Scene()
    assert [scene.add_shader(NODES, LINKS) for _ in range(3)] == [0, 1, 2]


def test_add_node_material_returns_dense_indices() -> None:
    """Three add_node_material calls on one shader return 0, 1, 2.

    Mutation: returning the shader index instead of the material index fails at the second call.
    """
    scene = _painterly.Scene()
    shader = scene.add_shader(NODES, LINKS)
    assert [scene.add_node_material(shader) for _ in range(3)] == [0, 1, 2]


def test_a_normal_linkable_default_is_accepted() -> None:
    """A NORMAL linkable input (Diffuse BSDF's Normal) takes an (x, y, z) default (card step 3).

    Mutation: leaving SocketType::NORMAL out of the float3 case of set_parameter_from_python makes
    add_shader raise "has no Python form" and this test fails.
    """
    scene = _painterly.Scene()
    assert scene.add_shader([("diffuse_bsdf", {}, {"Normal": (0.0, 0.0, 1.0)})], []) == 0


def test_clear_resets_shader_indices_to_zero() -> None:
    """After clear(), the next add_shader returns 0 again (Opus ruling 5 of card M6b B6).

    Mutation: removing `cycles_->shaders.clear()` from PainterlyScene::clear() makes the post-clear
    add_shader return 2, not 0.
    """
    scene = _painterly.Scene()
    assert [scene.add_shader(NODES, LINKS) for _ in range(2)] == [0, 1]
    scene.clear()
    assert scene.add_shader(NODES, LINKS) == 0


def test_an_unknown_node_type_raises_value_error_naming_it() -> None:
    """ "diffuse" is a Blender idname, not a Cycles type name (B8 maps it).

    Mutation: falling back to a null NodeType instead of raising makes the test fail.
    """
    with pytest.raises(ValueError, match="diffuse"):
        _painterly.Scene().add_shader([("diffuse", {}, {})], [])


def test_an_unknown_parameter_raises_value_error_naming_it() -> None:
    """ "Type" is a UI name; NodeType::find_input matches member names only.

    Mutation: looking parameters up by UI name would accept "Type" and fail this test.
    """
    with pytest.raises(ValueError, match="Type"):
        _painterly.Scene().add_shader([("math", {"Type": "multiply"}, {})], [])


def test_a_linkable_input_in_the_parameters_raises_value_error_naming_it() -> None:
    """A linkable input belongs in the defaults, not in the parameters.

    Mutation: skipping the LINKABLE check in the parameters loop accepts Value1 and fails this test.
    """
    with pytest.raises(ValueError, match="Value1"):
        _painterly.Scene().add_shader([("math", {"Value1": 0.5}, {})], [])


def test_an_unknown_linkable_input_raises_value_error_naming_it() -> None:
    """ "value1" is the member name, not the UI name "Value1", so it is unknown as a default.

    Mutation: looking defaults up by NodeType::find_input accepts "value1" and fails this test.
    """
    with pytest.raises(ValueError, match="value1"):
        _painterly.Scene().add_shader([("math", {}, {"value1": 0.5})], [])


def test_an_unknown_enum_name_raises_value_error_naming_it() -> None:
    """ "multiplied" is not a NodeEnum name of math_type.

    Mutation: skipping the enum existence check makes Node::set assert in a debug build, and in a
    release build sets nothing, so no exception is raised and this test fails.
    """
    with pytest.raises(ValueError, match="multiplied"):
        _painterly.Scene().add_shader([("math", {"math_type": "multiplied"}, {})], [])


def test_a_wrong_parameter_type_raises_type_error() -> None:
    """A bool parameter given a string raises TypeError.

    Mutation: passing the value through without the PyBool_Check fails this test.
    """
    with pytest.raises(TypeError):
        _painterly.Scene().add_shader([("math", {"use_clamp": "yes"}, {})], [])


def test_a_vector_array_parameter_takes_a_sequence_of_3_sequences() -> None:
    """Vector Curves' `curves` (VECTOR_ARRAY, VectorCurvesNode.inc:5) takes 3-sequences, as the
    COLOR_ARRAY of RGB Curves does; a sequence of reals or of 2-sequences raises TypeError.

    Mutation: dropping VECTOR_ARRAY from the array dispatch (python.cpp) makes the first call raise
    ValueError ("has no Python form") and fails this test.
    """
    curves = [(0.0, 0.25, 0.5), (1.0, 0.75, 0.5)]
    assert _painterly.Scene().add_shader([("vector_curves", {"curves": curves}, {})], []) == 0
    with pytest.raises(TypeError):
        _painterly.Scene().add_shader([("vector_curves", {"curves": [0.0, 1.0]}, {})], [])
    with pytest.raises(TypeError):
        _painterly.Scene().add_shader([("vector_curves", {"curves": [(0.0, 1.0)]}, {})], [])


def test_a_wrong_linkable_default_type_raises_type_error() -> None:
    """A float input given a string raises TypeError.

    Mutation: converting the default with a bare cast instead of as_real fails this test.
    """
    with pytest.raises(TypeError):
        _painterly.Scene().add_shader([("math", {}, {"Value1": "half"})], [])


def test_an_unknown_output_in_a_link_raises_value_error_naming_it() -> None:
    """ "value" is not an output of the math node; the output is "Value".

    Mutation: looking the output up case-insensitively would accept "value" and fail this test.
    """
    with pytest.raises(ValueError, match="value"):
        _painterly.Scene().add_shader(NODES, [(0, "value", 1, "Strength")])


def test_an_unknown_input_in_a_link_raises_value_error_naming_it() -> None:
    """ "strength" is not the input "Strength" of the emission node.

    Mutation: the same case-insensitive lookup as above would accept "strength" and fail this test.
    """
    with pytest.raises(ValueError, match="strength"):
        _painterly.Scene().add_shader(NODES, [(0, "Value", 1, "strength")])


def test_a_link_index_out_of_range_raises_value_error_naming_it() -> None:
    """Node 2 does not exist: the graph has two nodes, indices 0 and 1.

    Mutation: indexing created[to] without the range check reads past the end and fails this test.
    """
    with pytest.raises(ValueError, match="2"):
        _painterly.Scene().add_shader(NODES, [(0, "Value", 2, "Strength")])


def test_a_malformed_node_or_link_raises_type_error() -> None:
    """A node that is a 2-tuple and a link that is a 3-tuple both raise TypeError.

    Mutation: accepting a node of any length fails the first check.
    """
    with pytest.raises(TypeError):
        _painterly.Scene().add_shader([("math", {})], [])
    with pytest.raises(TypeError):
        _painterly.Scene().add_shader(NODES, [(0, "Value", 1)])


def test_a_rejected_add_shader_adds_no_shader() -> None:
    """After each rejection above, the next accepted add_shader still returns 0.

    Mutation: calling self.add_shader before the graph is validated leaves a shader behind, so the
    next accepted call returns 1 and this test fails.
    """
    rejected = [
        ([("diffuse", {}, {})], []),
        ([("math", {"Type": "multiply"}, {})], []),
        ([("math", {"Value1": 0.5}, {})], []),
        ([("math", {}, {"value1": 0.5})], []),
        ([("math", {"math_type": "multiplied"}, {})], []),
        ([("math", {"use_clamp": "yes"}, {})], []),
        ([("math", {}, {"Value1": "half"})], []),
        (NODES, [(0, "value", 1, "Strength")]),
        (NODES, [(0, "Value", 1, "strength")]),
        (NODES, [(0, "Value", 2, "Strength")]),
        ([("math", {})], []),
        (NODES, [(0, "Value", 1)]),
    ]
    for nodes, links in rejected:
        scene = _painterly.Scene()
        with pytest.raises((ValueError, TypeError)):
            scene.add_shader(nodes, links)
        assert scene.add_shader(NODES, LINKS) == 0, (nodes, links)
