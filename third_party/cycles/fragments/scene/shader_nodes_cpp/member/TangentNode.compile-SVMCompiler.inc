void TangentNode::compile(SVMCompiler &compiler)
{
  int attr;

  if (direction_type == NODE_TANGENT_UVMAP) {
    if (attribute.empty()) {
      attr = compiler.attribute(ATTR_STD_UV_TANGENT);
    }
    else {
      attr = compiler.attribute(ustring((string(attribute.c_str()) + ".tangent").c_str()));
    }
  }
  else {
    attr = compiler.attribute(ATTR_STD_GENERATED);
  }

  compiler.add_node(this,
                    NODE_TANGENT,
                    SVMNodeTangent{
                        .direction_type = direction_type,
                        .axis = axis,
                        .attr = attr,
                        .tangent_offset = compiler.output("Tangent"),
                    });
}
