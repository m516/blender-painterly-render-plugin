void RGBRampNode::compile(SVMCompiler &compiler)
{
  if (ramp.size() == 0 || ramp.size() != ramp_alpha.size()) {
    return;
  }

  compiler.add_node(this,
                    NODE_RGB_RAMP,
                    SVMNodeRGBRamp{.table_size = uint(ramp.size()),
                                   .fac = compiler.input_float("Fac"),
                                   .interpolate = interpolate,
                                   .color_offset = compiler.output("Color"),
                                   .alpha_offset = compiler.output("Alpha")});
  for (int i = 0; i < ramp.size(); i++) {
    compiler.add_node_data_float4(make_float4(ramp[i], ramp_alpha[i]));
  }
}
