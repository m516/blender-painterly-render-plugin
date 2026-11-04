void VectorMapRangeNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_VECTOR_MAP_RANGE,
                    SVMNodeVectorMapRange{
                        .range_type = range_type,
                        .use_clamp = use_clamp,
                        .value = compiler.input_float3("Vector"),
                        .from_min = compiler.input_float3("From_Min_FLOAT3"),
                        .from_max = compiler.input_float3("From_Max_FLOAT3"),
                        .to_min = compiler.input_float3("To_Min_FLOAT3"),
                        .to_max = compiler.input_float3("To_Max_FLOAT3"),
                        .steps = compiler.input_float3("Steps_FLOAT3"),
                        .result_offset = compiler.output("Vector"),
                    });
}
