void TranslucentBsdfNode::compile(SVMCompiler &compiler)
{
  BsdfNode::compile(compiler,
                    SVMNodeSimpleBsdfData{
                        .normal_offset = compiler.input_link("Normal"),
                    });
}
