void FloatCurveNode::constant_fold(const ConstantFolder &folder)
{

  /* evaluate fully constant node */
  if (folder.all_inputs_constant()) {
    if (curve.size() == 0) {
      return;
    }

    const float pos = (value - min_x) / (max_x - min_x);
    const float result = float_ramp_lookup(curve.data(), pos, true, extrapolate, curve.size());

    folder.make_constant(value + fac * (result - value));
  }
  /* remove no-op node */
  else if (!input("Factor")->link && fac == 0.0f) {
    /* link is not null because otherwise all inputs are constant */
    folder.bypass(input("Value")->link);
  }
}
