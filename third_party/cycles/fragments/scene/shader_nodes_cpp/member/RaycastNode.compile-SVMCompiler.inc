void RaycastNode::compile(SVMCompiler &compiler)
{
  uint num_linked_attributes = 0;
  for (const auto &attribute_output : attribute_outputs_) {
    assert(num_linked_attributes < std::numeric_limits<uint16_t>::max() - 1);
    if (!output(attribute_output.socket_id)->links.empty()) {
      ++num_linked_attributes;
    }
  }

  compiler.add_node(
      this,
      NODE_RAYCAST,
      SVMNodeRaycast{
          .position = compiler.input_float3("Position"),
          .direction = compiler.input_float3("Direction"),
          .distance = compiler.input_float("Length"),
          .bump_filter_width = (bump == SHADER_BUMP_CENTER) ? 0.0f : bump_filter_width,
          .only_local = only_local,
          .num_attributes = uint16_t(num_linked_attributes),
          .is_hit_offset = compiler.output("Is Hit"),
          .is_self_hit_offset = compiler.output("Self Hit"),
          .hit_distance_offset = compiler.output("Hit Distance"),
          .hit_position_offset = compiler.output("Hit Position"),
          .hit_normal_offset = compiler.output("Hit Normal"),
      });

  for (const auto &attribute_output : attribute_outputs_) {
    ShaderOutput *shader_output = output(attribute_output.socket_id);
    if (shader_output->links.empty()) {
      continue;
    }

    compiler.add_node(
        this,
        NODE_ATTR,
        SVMNodeAttr{
            .attr = int(compiler.attribute_standard(attribute_output.attribute_name)),
            .out_offset = compiler.output(shader_output),
            .output_type = get_node_attribute_output_type(attribute_output.attribute_output_type),
            .bump_offset = NODE_BUMP_OFFSET_CENTER,
            .store_derivatives = false,
            .bump_filter_width = 0.0f,
        });
  }
}
