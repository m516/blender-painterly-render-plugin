NODE_DEFINE(RaycastNode)
{
  NodeType *type = NodeType::add("raycast", create, NodeType::SHADER);

  SOCKET_IN_POINT(position, "Position", zero_float3(), SocketType::LINK_POSITION);
  SOCKET_IN_NORMAL(direction, "Direction", zero_float3(), SocketType::LINK_NORMAL);
  SOCKET_IN_FLOAT(length, "Length", 1.0f);

  SOCKET_OUT_FLOAT(is_hit, "Is Hit");
  SOCKET_OUT_FLOAT(is_self_hit, "Self Hit");
  SOCKET_OUT_FLOAT(hit_distance, "Hit Distance");
  SOCKET_OUT_POINT(hit_position, "Hit Position");
  SOCKET_OUT_NORMAL(hit_normal, "Hit Normal");

  SOCKET_BOOLEAN(only_local, "Only Local", false);

  return type;
}
