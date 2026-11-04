void GammaNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_GAMMA,
                    SVMNodeGamma{
                        .color = compiler.input_float3("Color"),
                        .gamma = compiler.input_float("Gamma"),
                        .out_offset = compiler.output("Color"),
                    });
}
