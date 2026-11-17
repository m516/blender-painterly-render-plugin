void SceneTimeNode::compile(OSLCompiler &compiler)
{
  compiler.add(this, "node_scene_time");
}
