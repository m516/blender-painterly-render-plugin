void UVMapNode::compile(SVMCompiler &compiler)
{
  const NodeBumpOffset bump_offset = shader_bump_to_node_bump_offset(bump);
  const bool use_derivative = need_derivatives() || (bump != SHADER_BUMP_NONE);
  const bool store_derivatives = need_derivatives();
  ShaderOutput *out = output("UV");

  if (!out->links.empty()) {
    if (from_dupli) {
      /* Dupli UV coordinates are constant, no bump offset. */
      compiler.add_node(this,
                        NODE_TEX_COORD,
                        SVMNodeTexCoord{
                            .texco_type = NODE_TEXCO_DUPLI_UV,
                            .bump_offset = NODE_BUMP_OFFSET_CENTER,
                            .store_derivatives = store_derivatives,
                            .out_offset = compiler.output("UV"),
                            .bump_filter_width = bump_filter_width,
                        },
                        use_derivative);
    }
    else {
      int attr;
      if (!attribute.empty()) {
        attr = compiler.attribute(attribute);
      }
      else {
        attr = compiler.attribute(ATTR_STD_UV);
      }

      compiler.add_node(this,
                        NODE_ATTR,
                        SVMNodeAttr{
                            .attr = attr,
                            .out_offset = compiler.output("UV"),
                            .output_type = NODE_ATTR_OUTPUT_FLOAT3,
                            .bump_offset = bump_offset,
                            .store_derivatives = store_derivatives,
                            .bump_filter_width = bump_filter_width,
                        },
                        use_derivative);
    }
  }
}
