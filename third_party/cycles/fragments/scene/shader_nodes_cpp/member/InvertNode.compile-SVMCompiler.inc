void InvertNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_INVERT,
                    SVMNodeInvert{
                        .color = compiler.input_float3("Color"),
                        .fac = compiler.input_float("Fac"),
                        .out_offset = compiler.output("Color"),
                    });
}
