void BlackbodyNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_BLACKBODY,
                    SVMNodeBlackbody{
                        .temperature = compiler.input_float("Temperature"),
                        .color_offset = compiler.output("Color"),
                    });
}
