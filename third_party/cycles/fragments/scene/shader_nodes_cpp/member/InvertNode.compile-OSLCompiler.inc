void InvertNode::compile(OSLCompiler &compiler)
{
  compiler.add(this, "node_invert");
}
