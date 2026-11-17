NODE_DEFINE(SceneTimeNode)
{
  NodeType *type = NodeType::add("scene_time", create, NodeType::SHADER);

  SOCKET_OUT_FLOAT(seconds, "Seconds");
  SOCKET_OUT_FLOAT(frame, "Frame");

  return type;
}
