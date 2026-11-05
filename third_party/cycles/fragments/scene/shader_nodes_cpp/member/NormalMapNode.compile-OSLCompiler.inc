void NormalMapNode::compile(OSLCompiler &compiler)
{
  if (space == NODE_NORMAL_MAP_TANGENT) {
    std::string attr_name, attr_sign_name;

    if (attribute.empty()) {
      if (base == NODE_NORMAL_MAP_BASE_DISPLACED) {
        attr_name = "geom:tangent";
        attr_sign_name = "geom:tangent_sign";
      }
      else {
        attr_name = "geom:undisplaced_tangent";
        attr_sign_name = "geom:undisplaced_tangent_sign";
      }
    }
    else {
      if (base == NODE_NORMAL_MAP_BASE_DISPLACED) {
        attr_name = string(attribute.c_str()) + ".tangent";
        attr_sign_name = string(attribute.c_str()) + ".tangent_sign";
      }
      else {
        attr_name = string(attribute.c_str()) + ".undisplaced_tangent";
        attr_sign_name = string(attribute.c_str()) + ".undisplaced_tangent_sign";
      }
    }

    compiler.parameter("attr_name", attr_name.c_str());
    compiler.parameter("attr_sign_name", attr_sign_name.c_str());
  }

  compiler.parameter(this, "space");
  compiler.parameter(this, "convention");
  compiler.parameter(this, "base");
  compiler.add(this, "node_normal_map");
}
