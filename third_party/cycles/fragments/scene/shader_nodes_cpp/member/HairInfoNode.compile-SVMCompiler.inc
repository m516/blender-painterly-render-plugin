void HairInfoNode::compile(SVMCompiler &compiler)
{
  ShaderOutput *out;

  out = output("Is Strand");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_HAIR_INFO,
                      SVMNodeHairInfo{
                          .info_type = NODE_INFO_CURVE_IS_STRAND,
                          .out_offset = compiler.output("Is Strand"),
                      });
  }

  out = output("Intercept");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_ATTR,
                      SVMNodeAttr{
                          .attr = int(compiler.attribute(ATTR_STD_CURVE_INTERCEPT)),
                          .out_offset = compiler.output("Intercept"),
                          .output_type = NODE_ATTR_OUTPUT_FLOAT,
                      });
  }

  out = output("Length");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_ATTR,
                      SVMNodeAttr{
                          .attr = int(compiler.attribute(ATTR_STD_CURVE_LENGTH)),
                          .out_offset = compiler.output("Length"),
                          .output_type = NODE_ATTR_OUTPUT_FLOAT,
                      });
  }

  out = output("Thickness");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_HAIR_INFO,
                      SVMNodeHairInfo{
                          .info_type = NODE_INFO_CURVE_THICKNESS,
                          .out_offset = compiler.output("Thickness"),
                      });
  }

  out = output("Tangent Normal");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_HAIR_INFO,
                      SVMNodeHairInfo{
                          .info_type = NODE_INFO_CURVE_TANGENT_NORMAL,
                          .out_offset = compiler.output("Tangent Normal"),
                      });
  }

  out = output("Random");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_ATTR,
                      SVMNodeAttr{
                          .attr = int(compiler.attribute(ATTR_STD_CURVE_RANDOM)),
                          .out_offset = compiler.output("Random"),
                          .output_type = NODE_ATTR_OUTPUT_FLOAT,
                      });
  }
}
