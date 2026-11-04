void CombineXYZNode::compile(SVMCompiler &compiler)
{
  const SVMStackOffset vector_out = compiler.output("Vector");
  compiler.add_node(this,
                    NODE_COMBINE_VECTOR,
                    SVMNodeCombineVector{
                        .in = compiler.input_float("X"),
                        .vector_index = 0,
                        .out_offset = vector_out,
                    });
  compiler.add_node(this,
                    NODE_COMBINE_VECTOR,
                    SVMNodeCombineVector{
                        .in = compiler.input_float("Y"),
                        .vector_index = 1,
                        .out_offset = vector_out,
                    });
  compiler.add_node(this,
                    NODE_COMBINE_VECTOR,
                    SVMNodeCombineVector{
                        .in = compiler.input_float("Z"),
                        .vector_index = 2,
                        .out_offset = vector_out,
                    });
}
