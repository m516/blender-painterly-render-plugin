void VectorDisplacementNode::compile(SVMCompiler &compiler)
{
  int attr = 0;
  int attr_sign = 0;

  if (space == NODE_NORMAL_MAP_TANGENT) {
    if (attribute.empty()) {
      attr = compiler.attribute(ATTR_STD_UV_TANGENT_UNDISPLACED);
      attr_sign = compiler.attribute(ATTR_STD_UV_TANGENT_SIGN_UNDISPLACED);
    }
    else {
      attr = compiler.attribute(
          ustring((string(attribute.c_str()) + ".undisplaced_tangent").c_str()));
      attr_sign = compiler.attribute(
          ustring((string(attribute.c_str()) + ".undisplaced_tangent_sign").c_str()));
    }
  }

  compiler.add_node(
      this,
      NODE_VECTOR_DISPLACEMENT,
      SVMNodeVectorDisplacement{.space = space,
                                .vector = compiler.input_float3("Vector"),
                                .midlevel = compiler.input_float("Midlevel"),
                                .scale = compiler.input_float("Scale"),
                                .attr = attr,
                                .attr_sign = attr_sign,
                                .displacement_offset = compiler.output("Displacement")});
}
