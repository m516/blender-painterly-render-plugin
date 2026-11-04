void BrightContrastNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_BRIGHTCONTRAST,
                    SVMNodeBrightContrast{
                        .color = compiler.input_float3("Color"),
                        .bright = compiler.input_float("Bright"),
                        .contrast = compiler.input_float("Contrast"),
                        .out_offset = compiler.output("Color"),
                    });
}
