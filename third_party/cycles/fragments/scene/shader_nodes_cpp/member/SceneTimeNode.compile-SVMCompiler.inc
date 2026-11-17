void SceneTimeNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_SCENE_TIME,
                    SVMNodeSceneTime{.seconds_out = compiler.output("Seconds"),
                                     .frame_out = compiler.output("Frame")});
}
