void VectorCurvesNode::compile(SVMCompiler &compiler)
{
  CurvesNode::compile(compiler, input("Vector"), output("Vector"));
}
