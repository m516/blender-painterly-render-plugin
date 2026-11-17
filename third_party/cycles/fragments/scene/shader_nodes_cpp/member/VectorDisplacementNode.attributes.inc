void VectorDisplacementNode::attributes(Shader *shader, AttributeRequestSet *attributes)
{
  if (shader->has_surface_link() && space == NODE_NORMAL_MAP_TANGENT) {
    if (attribute.empty()) {
      attributes->add(ATTR_STD_UV);
      attributes->add(ATTR_STD_UV_TANGENT_UNDISPLACED);
      attributes->add(ATTR_STD_UV_TANGENT_SIGN_UNDISPLACED);
    }
    else {
      attributes->add(attribute);
      attributes->add(ustring((string(attribute.c_str()) + ".undisplaced_tangent").c_str()));
      attributes->add(ustring((string(attribute.c_str()) + ".undisplaced_tangent_sign").c_str()));
    }
  }

  ShaderNode::attributes(shader, attributes);
}
