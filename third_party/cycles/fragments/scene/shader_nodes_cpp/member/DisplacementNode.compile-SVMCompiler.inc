void DisplacementNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_DISPLACEMENT,
                    SVMNodeDisplacement{.space = space,
                                        .height = compiler.input_float("Height"),
                                        .midlevel = compiler.input_float("Midlevel"),
                                        .scale = compiler.input_float("Scale"),
                                        .normal_offset = compiler.input_link("Normal"),
                                        .out_offset = compiler.output("Displacement")});
}
