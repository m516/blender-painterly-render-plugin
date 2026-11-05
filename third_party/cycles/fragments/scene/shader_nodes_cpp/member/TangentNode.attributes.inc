void TangentNode::attributes(Shader *shader, AttributeRequestSet *attributes)
{
  if (shader->has_surface_link()) {
    if (direction_type == NODE_TANGENT_UVMAP) {
      if (attribute.empty()) {
        /* We don't need the UV ourselves, but we need to compute the tangent from it. */
        attributes->add(ATTR_STD_UV);
        attributes->add(ATTR_STD_UV_TANGENT);
      }
      else {
        attributes->add(attribute);
        attributes->add(ustring((string(attribute.c_str()) + ".tangent").c_str()));
      }
    }
    else {
      attributes->add(ATTR_STD_GENERATED);
    }
  }

  ShaderNode::attributes(shader, attributes);
}
