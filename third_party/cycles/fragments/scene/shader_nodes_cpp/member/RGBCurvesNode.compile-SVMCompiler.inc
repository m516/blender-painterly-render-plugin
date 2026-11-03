void RGBCurvesNode::compile(SVMCompiler &compiler)
{
  CurvesNode::compile(compiler, input("Color"), output("Color"));
}
