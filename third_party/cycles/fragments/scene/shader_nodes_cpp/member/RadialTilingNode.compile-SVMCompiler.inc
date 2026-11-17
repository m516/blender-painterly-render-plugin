void RadialTilingNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_RADIAL_TILING,
                    SVMNodeRadialTiling{
                        .vector = compiler.input_float3("Vector"),
                        .r_gon_sides = compiler.input_float("Sides"),
                        .r_gon_roundness = compiler.input_float("Roundness"),
                        .normalize_r_gon_parameter = use_normalize,
                        .segment_coordinates_offset = compiler.output("Segment Coordinates"),
                        .segment_id_offset = compiler.output("Segment ID"),
                        .max_unit_parameter_offset = compiler.output("Segment Width"),
                        .x_axis_A_angle_bisector_offset = compiler.output("Segment Rotation"),
                    });
}
