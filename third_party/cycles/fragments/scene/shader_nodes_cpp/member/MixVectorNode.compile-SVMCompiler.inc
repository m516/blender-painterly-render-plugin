void MixVectorNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_MIX_VECTOR,
                    SVMNodeMixVector{
                        .a = compiler.input_float3("A"),
                        .b = compiler.input_float3("B"),
                        .fac = compiler.input_float("Factor"),
                        .use_clamp = use_clamp,
                        .result_offset = compiler.output("Result"),
                    });
}
