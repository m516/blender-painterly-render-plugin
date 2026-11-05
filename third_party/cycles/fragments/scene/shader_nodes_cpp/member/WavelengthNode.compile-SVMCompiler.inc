void WavelengthNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_WAVELENGTH,
                    SVMNodeWavelength{
                        .wavelength = compiler.input_float("Wavelength"),
                        .color_offset = compiler.output("Color"),
                    });
}
