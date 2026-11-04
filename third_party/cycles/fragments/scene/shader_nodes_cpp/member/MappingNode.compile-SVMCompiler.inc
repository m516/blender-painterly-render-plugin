void MappingNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_MAPPING,
                    SVMNodeMapping{
                        .mapping_type = mapping_type,
                        .vector = compiler.input_float3("Vector"),
                        .location = compiler.input_float3("Location"),
                        .rotation = compiler.input_float3("Rotation"),
                        .scale = compiler.input_float3("Scale"),
                        .result_offset = compiler.output("Vector"),
                    });
}
