void NormalMapNode::compile(SVMCompiler &compiler)
{
  int attr_id = 0;
  int attr_sign_id = 0;

  if (space == NODE_NORMAL_MAP_TANGENT) {
    if (attribute.empty()) {
      if (base == NODE_NORMAL_MAP_BASE_DISPLACED) {
        attr_id = compiler.attribute(ATTR_STD_UV_TANGENT);
        attr_sign_id = compiler.attribute(ATTR_STD_UV_TANGENT_SIGN);
      }
      else {
        attr_id = compiler.attribute(ATTR_STD_UV_TANGENT_UNDISPLACED);
        attr_sign_id = compiler.attribute(ATTR_STD_UV_TANGENT_SIGN_UNDISPLACED);
      }
    }
    else {
      if (base == NODE_NORMAL_MAP_BASE_DISPLACED) {
        attr_id = compiler.attribute(ustring((string(attribute.c_str()) + ".tangent").c_str()));
        attr_sign_id = compiler.attribute(
            ustring((string(attribute.c_str()) + ".tangent_sign").c_str()));
      }
      else {
        attr_id = compiler.attribute(
            ustring((string(attribute.c_str()) + ".undisplaced_tangent").c_str()));
        attr_sign_id = compiler.attribute(
            ustring((string(attribute.c_str()) + ".undisplaced_tangent_sign").c_str()));
      }
    }
  }

  compiler.add_node(this,
                    NODE_NORMAL_MAP,
                    SVMNodeNormalMap{
                        .space = space,
                        .invert_green = (convention == NODE_NORMAL_MAP_CONVENTION_DIRECTX) ? 1 : 0,
                        .use_original_base = (base == NODE_NORMAL_MAP_BASE_ORIGINAL) ? 1 : 0,
                        .attr = attr_id,
                        .attr_sign = attr_sign_id,
                        .color = compiler.input_float3("Color"),
                        .strength = compiler.input_float("Strength"),
                        .normal_offset = compiler.output("Normal"),
                    });
}
