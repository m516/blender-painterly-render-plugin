void HSVNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_HSV,
                    SVMNodeHSV{
                        .color = compiler.input_float3("Color"),
                        .hue = compiler.input_float("Hue"),
                        .sat = compiler.input_float("Saturation"),
                        .val = compiler.input_float("Value"),
                        .fac = compiler.input_float("Fac"),
                        .out_color_offset = compiler.output("Color"),
                    });
}
