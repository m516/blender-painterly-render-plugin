void RaycastNode::global_attributes(Shader *shader, AttributeRequestSet *attributes)
{
  for (const AttributeOutput &attribute_output : attribute_outputs_) {
    AttributeNode::add_named_attribute_request(attributes, attribute_output.attribute_name);
  }

  ShaderNode::global_attributes(shader, attributes);
}
