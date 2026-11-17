void VectorDisplacementNode::compile(OSLCompiler &compiler)
{
  if (space == NODE_NORMAL_MAP_TANGENT) {
    if (attribute.empty()) {
      compiler.parameter("attr_name", ustring("geom:undisplaced_tangent"));
      compiler.parameter("attr_sign_name", ustring("geom:undisplaced_tangent_sign"));
    }
    else {
      compiler.parameter("attr_name",
                         ustring((string(attribute.c_str()) + ".undisplaced_tangent").c_str()));
      compiler.parameter(
          "attr_sign_name",
          ustring((string(attribute.c_str()) + ".undisplaced_tangent_sign").c_str()));
    }
  }

  compiler.parameter(this, "space");
  compiler.add(this, "node_vector_displacement");
}
