void RGBToBWNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_CONVERT,
                    SVMNodeConvert{
                        .convert_type = NODE_CONVERT_CF,
                        .from_offset = compiler.input_link("Color"),
                        .to_offset = compiler.output("Val"),
                    });
}
