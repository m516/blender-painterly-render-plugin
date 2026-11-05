void FresnelNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_FRESNEL,
                    SVMNodeFresnel{
                        .ior = compiler.input_float("IOR"),
                        .normal_offset = compiler.input_link("Normal"),
                        .out_offset = compiler.output("Fac"),
                    });
}
