void HoldoutNode::compile(SVMCompiler &compiler)
{
  const float3 value = one_float3();
  compiler.add_node(this,
                    NODE_CLOSURE_SET_WEIGHT,
                    SVMNodeClosureSetWeight{
                        .rgb = value,
                    });
  compiler.add_node(this,
                    NODE_CLOSURE_HOLDOUT,
                    SVMNodeClosureHoldout{
                        .mix_weight_offset = compiler.closure_mix_weight_offset(),
                    });
}
