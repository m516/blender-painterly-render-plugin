NODE_DEFINE(RadialTilingNode)
{
  NodeType *type = NodeType::add("radial_tiling", create, NodeType::SHADER);

  SOCKET_BOOLEAN(use_normalize, "Normalize", false);
  SOCKET_IN_POINT(vector, "Vector", zero_float3());
  SOCKET_IN_FLOAT(r_gon_sides, "Sides", 5.0f);
  SOCKET_IN_FLOAT(r_gon_roundness, "Roundness", 0.0f);

  SOCKET_OUT_POINT(segment_coordinates, "Segment Coordinates");
  SOCKET_OUT_FLOAT(segment_id, "Segment ID");
  SOCKET_OUT_FLOAT(max_unit_parameter, "Segment Width");
  SOCKET_OUT_FLOAT(x_axis_A_angle_bisector, "Segment Rotation");

  return type;
}
