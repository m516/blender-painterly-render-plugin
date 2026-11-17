void LayerWeightNode::compile(SVMCompiler &compiler)
{
  ShaderOutput *fresnel_out = output("Fresnel");
  ShaderOutput *facing_out = output("Facing");

  if (!fresnel_out->links.empty()) {
    compiler.add_node(this,
                      NODE_LAYER_WEIGHT,
                      SVMNodeLayerWeight{
                          .weight_type = NODE_LAYER_WEIGHT_FRESNEL,
                          .blend = compiler.input_float("Blend"),
                          .normal_offset = compiler.input_link("Normal"),
                          .out_offset = compiler.output("Fresnel"),
                      });
  }

  if (!facing_out->links.empty()) {
    compiler.add_node(this,
                      NODE_LAYER_WEIGHT,
                      SVMNodeLayerWeight{
                          .weight_type = NODE_LAYER_WEIGHT_FACING,
                          .blend = compiler.input_float("Blend"),
                          .normal_offset = compiler.input_link("Normal"),
                          .out_offset = compiler.output("Facing"),
                      });
  }
}
