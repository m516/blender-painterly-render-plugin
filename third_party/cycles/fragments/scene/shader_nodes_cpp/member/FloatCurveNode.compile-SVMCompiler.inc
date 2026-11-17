void FloatCurveNode::compile(SVMCompiler &compiler)
{
  if (curve.size() == 0) {
    return;
  }

  compiler.add_node(this,
                    NODE_FLOAT_CURVE,
                    SVMNodeFloatCurve{
                        .fac = compiler.input_float("Factor"),
                        .value_in = compiler.input_float("Value"),
                        .min_x = min_x,
                        .max_x = max_x,
                        .table_size = uint(curve.size()),
                        .extrapolate = extrapolate,
                        .out_offset = compiler.output("Value"),
                    });
  for (int i = 0; i < curve.size(); i++) {
    compiler.add_node_data_float(curve[i]);
  }
}
