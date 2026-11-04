void MixVectorNonUniformNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_MIX_VECTOR_NON_UNIFORM,
                    SVMNodeMixVectorNonUniform{
                        .a = compiler.input_float3("A"),
                        .b = compiler.input_float3("B"),
                        .fac = compiler.input_float3("Factor"),
                        .use_clamp = use_clamp,
                        .result_offset = compiler.output("Result"),
                    });
}
