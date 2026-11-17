void RadialTilingNode::compile(OSLCompiler &compiler)
{
  compiler.parameter(this, "use_normalize");
  compiler.add(this, "node_radial_tiling");
}
