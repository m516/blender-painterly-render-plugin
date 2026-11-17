void ObjectInfoNode::compile(SVMCompiler &compiler)
{
  ShaderOutput *out = output("Location");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_OBJECT_INFO,
                      SVMNodeObjectInfo{
                          .info_type = NODE_INFO_OB_LOCATION,
                          .out_offset = compiler.output("Location"),
                      });
  }

  out = output("Color");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_OBJECT_INFO,
                      SVMNodeObjectInfo{
                          .info_type = NODE_INFO_OB_COLOR,
                          .out_offset = compiler.output("Color"),
                      });
  }

  out = output("Alpha");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_OBJECT_INFO,
                      SVMNodeObjectInfo{
                          .info_type = NODE_INFO_OB_ALPHA,
                          .out_offset = compiler.output("Alpha"),
                      });
  }

  out = output("Object Index");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_OBJECT_INFO,
                      SVMNodeObjectInfo{
                          .info_type = NODE_INFO_OB_INDEX,
                          .out_offset = compiler.output("Object Index"),
                      });
  }

  out = output("Material Index");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_OBJECT_INFO,
                      SVMNodeObjectInfo{
                          .info_type = NODE_INFO_MAT_INDEX,
                          .out_offset = compiler.output("Material Index"),
                      });
  }

  out = output("Random");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_OBJECT_INFO,
                      SVMNodeObjectInfo{
                          .info_type = NODE_INFO_OB_RANDOM,
                          .out_offset = compiler.output("Random"),
                      });
  }
}
