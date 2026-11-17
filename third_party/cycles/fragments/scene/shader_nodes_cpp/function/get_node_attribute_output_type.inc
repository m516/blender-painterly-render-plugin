static NodeAttributeOutputType get_node_attribute_output_type(
    const RaycastNode::AttributeOutputType attribute_output_type)
{
  switch (attribute_output_type) {
    case RaycastNode::ATTR_OUTPUT_FLOAT3:
      return NODE_ATTR_OUTPUT_FLOAT3;
    case RaycastNode::ATTR_OUTPUT_FLOAT:
      return NODE_ATTR_OUTPUT_FLOAT;
    case RaycastNode::ATTR_OUTPUT_FLOAT_ALPHA:
      return NODE_ATTR_OUTPUT_FLOAT_ALPHA;
  }
  LOG_DFATAL << "Invalid attribute output type " << int(attribute_output_type);
  return NODE_ATTR_OUTPUT_FLOAT;
}
