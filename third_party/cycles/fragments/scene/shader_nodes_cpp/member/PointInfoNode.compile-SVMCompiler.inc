void PointInfoNode::compile(SVMCompiler &compiler)
{
  ShaderOutput *out;

  out = output("Position");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_POINT_INFO,
                      SVMNodePointInfo{
                          .info_type = NODE_INFO_POINT_POSITION,
                          .out_offset = compiler.output("Position"),
                      });
  }

  out = output("Radius");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_POINT_INFO,
                      SVMNodePointInfo{
                          .info_type = NODE_INFO_POINT_RADIUS,
                          .out_offset = compiler.output("Radius"),
                      });
  }

  out = output("Random");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_ATTR,
                      SVMNodeAttr{
                          .attr = int(compiler.attribute(ATTR_STD_POINT_RANDOM)),
                          .out_offset = compiler.output("Random"),
                          .output_type = NODE_ATTR_OUTPUT_FLOAT,
                      });
  }
}
