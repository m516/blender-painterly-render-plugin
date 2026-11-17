void SheenBsdfNode::compile(SVMCompiler &compiler)
{
  closure = distribution;
  BsdfNode::compile(compiler,
                    SVMNodeSimpleBsdfData{
                        .param1 = compiler.input_float("Roughness"),
                        .normal_offset = compiler.input_link("Normal"),
                    });
}
