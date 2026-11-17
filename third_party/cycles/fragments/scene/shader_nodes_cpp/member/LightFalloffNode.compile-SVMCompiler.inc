void LightFalloffNode::compile(SVMCompiler &compiler)
{
  ShaderOutput *out = output("Quadratic");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_FALLOFF,
                      SVMNodeLightFalloff{
                          .falloff_type = NODE_LIGHT_FALLOFF_QUADRATIC,
                          .strength = compiler.input_float("Strength"),
                          .smooth = compiler.input_float("Smooth"),
                          .out_offset = compiler.output("Quadratic"),
                      });
  }

  out = output("Linear");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_FALLOFF,
                      SVMNodeLightFalloff{
                          .falloff_type = NODE_LIGHT_FALLOFF_LINEAR,
                          .strength = compiler.input_float("Strength"),
                          .smooth = compiler.input_float("Smooth"),
                          .out_offset = compiler.output("Linear"),
                      });
  }

  out = output("Constant");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_FALLOFF,
                      SVMNodeLightFalloff{
                          .falloff_type = NODE_LIGHT_FALLOFF_CONSTANT,
                          .strength = compiler.input_float("Strength"),
                          .smooth = compiler.input_float("Smooth"),
                          .out_offset = compiler.output("Constant"),
                      });
  }
}
