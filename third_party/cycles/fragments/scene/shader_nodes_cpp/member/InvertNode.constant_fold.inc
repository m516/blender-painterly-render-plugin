void InvertNode::constant_fold(const ConstantFolder &folder)
{
  ShaderInput *color_in = input("Color");

  if (!input("Fac")->link) {
    /* evaluate fully constant node */
    if (!color_in->link) {
      folder.make_constant(interp(color, one_float3() - color, fac));
    }
    /* remove no-op node */
    else if (fac == 0.0f) {
      folder.bypass(color_in->link);
    }
  }
}
