void CameraNode::compile(OSLCompiler &compiler)
{
  compiler.add(this, "node_camera");
}
