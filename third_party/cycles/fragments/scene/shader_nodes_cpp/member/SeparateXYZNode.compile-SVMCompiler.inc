void SeparateXYZNode::compile(SVMCompiler &compiler)
{
  const SVMInputFloat3 vector_in = compiler.input_float3("Vector");
  compiler.add_node(this,
                    NODE_SEPARATE_VECTOR,
                    SVMNodeSeparateVector{
                        .vector = vector_in,
                        .vector_index = 0,
                        .out_offset = compiler.output("X"),
                    });
  compiler.add_node(this,
                    NODE_SEPARATE_VECTOR,
                    SVMNodeSeparateVector{
                        .vector = vector_in,
                        .vector_index = 1,
                        .out_offset = compiler.output("Y"),
                    });
  compiler.add_node(this,
                    NODE_SEPARATE_VECTOR,
                    SVMNodeSeparateVector{
                        .vector = vector_in,
                        .vector_index = 2,
                        .out_offset = compiler.output("Z"),
                    });
}
