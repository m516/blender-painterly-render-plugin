void CurvesNode::compile(SVMCompiler &compiler, ShaderInput *value_in, ShaderOutput *value_out)
{
  if (curves.size() == 0) {
    return;
  }

  compiler.add_node(this,
                    NODE_CURVES,
                    SVMNodeCurves{.color = compiler.input_float3(value_in->name().c_str()),
                                  .fac = compiler.input_float("Fac"),
                                  .min_x = min_x,
                                  .max_x = max_x,
                                  .table_size = uint(curves.size()),
                                  .extrapolate = extrapolate,
                                  .out_offset = compiler.output(value_out->name().c_str())});
  for (int i = 0; i < curves.size(); i++) {
    compiler.add_node_data_float4(make_float4(curves[i]));
  }
}
