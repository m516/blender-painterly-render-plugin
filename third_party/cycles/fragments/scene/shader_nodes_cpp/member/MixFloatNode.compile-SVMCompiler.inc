void MixFloatNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_MIX_FLOAT,
                    SVMNodeMixFloat{
                        .fac = compiler.input_float("Factor"),
                        .a = compiler.input_float("A"),
                        .b = compiler.input_float("B"),
                        .use_clamp = use_clamp,
                        .result_offset = compiler.output("Result"),
                    });
}
