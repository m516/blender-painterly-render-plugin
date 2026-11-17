static SocketType::Type get_socket_type(
    const RaycastNode::AttributeOutputType attribute_output_type)
{
  switch (attribute_output_type) {
    case RaycastNode::ATTR_OUTPUT_FLOAT3:
      return SocketType::VECTOR;
    case RaycastNode::ATTR_OUTPUT_FLOAT:
      return SocketType::FLOAT;
    case RaycastNode::ATTR_OUTPUT_FLOAT_ALPHA:
      return SocketType::FLOAT;
  }
  LOG_DFATAL << "Invalid attribute output type " << int(attribute_output_type);
  return SocketType::UNDEFINED;
}
