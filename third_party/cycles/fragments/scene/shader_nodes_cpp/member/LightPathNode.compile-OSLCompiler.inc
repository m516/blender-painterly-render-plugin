void LightPathNode::compile(OSLCompiler &compiler)
{
  compiler.add(this, "node_light_path");
}
