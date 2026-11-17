void ToonBsdfNode::compile(SVMCompiler &compiler)
{
  closure = component;
  BsdfNode::compile(compiler,
                    SVMNodeToonBsdfData{
                        .size = compiler.input_float("Size"),
                        .smooth = compiler.input_float("Smooth"),
                        .normal_offset = compiler.input_link("Normal"),
                    });
}
