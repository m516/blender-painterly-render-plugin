RaycastNode::RaycastNode(const RaycastNode &other)
    : ShaderNode(other),
      position(other.position),
      direction(other.direction),
      length(other.length),
      only_local(other.only_local)
{
  for (const AttributeOutput &other_attribute_output : other.attribute_outputs_) {
    /* The ShaderNode() is expected to only take care of sockets that are part of the node type. */
    assert(output(other_attribute_output.socket_id) == nullptr);

    add_output_attribute_socket(other_attribute_output.attribute_name,
                                other_attribute_output.attribute_output_type,
                                other_attribute_output.socket_id);
  }
}
