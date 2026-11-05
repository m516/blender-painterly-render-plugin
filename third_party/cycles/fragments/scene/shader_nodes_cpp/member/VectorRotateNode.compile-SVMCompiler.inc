void VectorRotateNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_VECTOR_ROTATE,
                    SVMNodeVectorRotate{
                        .rotate_type = rotate_type,
                        .vector = compiler.input_float3("Vector"),
                        .center = compiler.input_float3("Center"),
                        .axis = compiler.input_float3("Axis"),
                        .rotation = compiler.input_float3("Rotation"),
                        .angle = compiler.input_float("Angle"),
                        .invert = invert,
                        .result_offset = compiler.output("Vector"),
                    });
}
