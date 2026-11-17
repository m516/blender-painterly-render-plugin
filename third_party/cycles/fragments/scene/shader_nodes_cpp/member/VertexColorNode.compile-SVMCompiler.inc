void VertexColorNode::compile(SVMCompiler &compiler)
{
  const NodeBumpOffset bump_offset = shader_bump_to_node_bump_offset(bump);
  int layer_id = 0;

  if (!layer_name.empty()) {
    layer_id = compiler.attribute(layer_name);
  }
  else {
    layer_id = compiler.attribute(ATTR_STD_VERTEX_COLOR);
  }

  compiler.add_node(this,
                    NODE_VERTEX_COLOR,
                    SVMNodeVertexColor{
                        .layer_id = uint8_t(layer_id),
                        .color_offset = compiler.output("Color"),
                        .alpha_offset = compiler.output("Alpha"),
                        .bump_offset = bump_offset,
                        .bump_filter_width = bump_filter_width,
                    });
}
