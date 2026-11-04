void CombineColorNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_COMBINE_COLOR,
                    SVMNodeCombineColor{
                        .color_type = color_type,
                        .red = compiler.input_float("Red"),
                        .green = compiler.input_float("Green"),
                        .blue = compiler.input_float("Blue"),
                        .color_offset = compiler.output("Color"),
                    });
}
