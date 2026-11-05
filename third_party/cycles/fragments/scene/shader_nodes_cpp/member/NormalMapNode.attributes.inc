void NormalMapNode::attributes(Shader *shader, AttributeRequestSet *attributes)
{
  if (shader->has_surface_link() && space == NODE_NORMAL_MAP_TANGENT) {
    if (attribute.empty()) {
      /* We don't need the UV ourselves, but we need to compute the tangent from it. */
      attributes->add(ATTR_STD_UV);
      if (base == NODE_NORMAL_MAP_BASE_DISPLACED) {
        attributes->add(ATTR_STD_UV_TANGENT);
        attributes->add(ATTR_STD_UV_TANGENT_SIGN);
      }
      else {
        attributes->add(ATTR_STD_UV_TANGENT_UNDISPLACED);
        attributes->add(ATTR_STD_UV_TANGENT_SIGN_UNDISPLACED);
        attributes->add(ATTR_STD_NORMAL_UNDISPLACED);
      }
    }
    else {
      attributes->add(attribute);
      if (base == NODE_NORMAL_MAP_BASE_DISPLACED) {
        attributes->add(ustring((string(attribute.c_str()) + ".tangent").c_str()));
        attributes->add(ustring((string(attribute.c_str()) + ".tangent_sign").c_str()));
      }
      else {
        attributes->add(ustring((string(attribute.c_str()) + ".undisplaced_tangent").c_str()));
        attributes->add(
            ustring((string(attribute.c_str()) + ".undisplaced_tangent_sign").c_str()));
        attributes->add(ATTR_STD_NORMAL_UNDISPLACED);
      }
    }
  }

  ShaderNode::attributes(shader, attributes);
}
