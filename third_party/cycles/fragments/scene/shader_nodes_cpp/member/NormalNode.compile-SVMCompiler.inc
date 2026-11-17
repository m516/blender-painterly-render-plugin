void NormalNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_NORMAL,
                    SVMNodeNormal{
                        .in_normal = compiler.input_float3("Normal"),
                        .out_normal_offset = compiler.output("Normal"),
                        .out_dot_offset = compiler.output("Dot"),
                        .direction_x = direction.x,
                        .direction_y = direction.y,
                        .direction_z = direction.z,
                    });
}
