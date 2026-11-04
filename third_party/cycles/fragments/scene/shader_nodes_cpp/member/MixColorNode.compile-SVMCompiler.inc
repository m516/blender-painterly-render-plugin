void MixColorNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_MIX_COLOR,
                    SVMNodeMixColor{
                        .blend_type = blend_type,
                        .a = compiler.input_float3("A"),
                        .b = compiler.input_float3("B"),
                        .fac = compiler.input_float("Factor"),
                        .use_clamp = use_clamp,
                        .use_clamp_result = use_clamp_result,
                        .result_offset = compiler.output("Result"),
                    });
}
