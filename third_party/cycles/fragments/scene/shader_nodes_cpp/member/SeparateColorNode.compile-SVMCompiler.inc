void SeparateColorNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_SEPARATE_COLOR,
                    SVMNodeSeparateColor{
                        .color_type = color_type,
                        .color = compiler.input_float3("Color"),
                        .red_offset = compiler.output("Red"),
                        .green_offset = compiler.output("Green"),
                        .blue_offset = compiler.output("Blue"),
                    });
}
