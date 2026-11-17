void WireframeNode::compile(SVMCompiler &compiler)
{
  NodeBumpOffset bump_offset = NODE_BUMP_OFFSET_CENTER;
  if (bump == SHADER_BUMP_DX) {
    bump_offset = NODE_BUMP_OFFSET_DX;
  }
  else if (bump == SHADER_BUMP_DY) {
    bump_offset = NODE_BUMP_OFFSET_DY;
  }
  compiler.add_node(this,
                    NODE_WIREFRAME,
                    SVMNodeWireframe{
                        .in_size = compiler.input_float("Size"),
                        .bump_filter_width = bump_filter_width,
                        .use_pixel_size = use_pixel_size,
                        .bump_offset = bump_offset,
                        .out_fac_offset = compiler.output("Fac"),
                    });
}
