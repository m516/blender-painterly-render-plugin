void HSVNode::compile(OSLCompiler &compiler)
{
  compiler.add(this, "node_hsv");
}
