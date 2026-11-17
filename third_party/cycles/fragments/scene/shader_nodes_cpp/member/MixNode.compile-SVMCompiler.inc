void MixNode::compile(SVMCompiler &compiler)
{
  const SVMStackOffset color_offset = compiler.output("Color");

  compiler.add_node(this,
                    NODE_MIX,
                    SVMNodeMix{
                        .mix_type = mix_type,
                        .c1 = compiler.input_float3("Color1"),
                        .c2 = compiler.input_float3("Color2"),
                        .fac = compiler.input_float("Fac"),
                        .result_offset = color_offset,
                    });

  if (use_clamp) {
    compiler.add_node(this,
                      NODE_MIX,
                      SVMNodeMix{
                          .mix_type = NODE_MIX_CLAMP,
                          .c1 = compiler.input_float3_from_offset(color_offset),
                          .c2 = SVMInputFloat3{{0}, {0}, {0}},
                          .fac = SVMInputFloat{0},
                          .result_offset = color_offset,
                      });
  }
}
