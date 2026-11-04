ShaderNodeType ImageTextureNode::shader_node_type() const
{
  if (projection != NODE_IMAGE_PROJ_BOX) {
    return NODE_TEX_IMAGE;
  }
  return NODE_TEX_IMAGE_BOX;
}
