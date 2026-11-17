void RaycastNode::compile(OSLCompiler &compiler)
{
  /* Collect and pass the names of per-output-type attributes. */
  array<ustring> float_attribute_names;
  array<ustring> alpha_attribute_names;
  array<ustring> vector_attribute_names;
  for (const auto &attribute_output : attribute_outputs_) {
    switch (attribute_output.attribute_output_type) {
      case ATTR_OUTPUT_FLOAT:
        float_attribute_names.push_back_slow(attribute_output.attribute_name);
        break;
      case ATTR_OUTPUT_FLOAT_ALPHA:
        alpha_attribute_names.push_back_slow(attribute_output.attribute_name);
        break;
      case ATTR_OUTPUT_FLOAT3:
        vector_attribute_names.push_back_slow(attribute_output.attribute_name);
        break;
    }
  }
  compiler.parameter_string_array("float_attribute_names", float_attribute_names);
  compiler.parameter_string_array("alpha_attribute_names", alpha_attribute_names);
  compiler.parameter_string_array("vector_attribute_names", vector_attribute_names);

  compiler.parameter(this, "only_local");
  compiler.parameter("bump_filter_width", (bump == SHADER_BUMP_CENTER) ? 0.0f : bump_filter_width);
  compiler.add(this, "node_raycast");

  int float_attr_index = 0;
  int alpha_attr_index = 0;
  int vector_attr_index = 0;
  for (const auto &attribute_output : attribute_outputs_) {
    switch (attribute_output.attribute_output_type) {
      case ATTR_OUTPUT_FLOAT:
        compiler.parameter("attribute_index", float_attr_index);
        compiler.add_output_converter(this,
                                      "node_raycast_attr_float",
                                      "float_attributes",
                                      "float_attributes",
                                      "value",
                                      attribute_output.socket_id);
        ++float_attr_index;
        break;
      case ATTR_OUTPUT_FLOAT_ALPHA:
        compiler.parameter("attribute_index", alpha_attr_index);
        compiler.add_output_converter(this,
                                      "node_raycast_attr_float",
                                      "alpha_attributes",
                                      "float_attributes",
                                      "value",
                                      attribute_output.socket_id);
        ++alpha_attr_index;
        break;
      case ATTR_OUTPUT_FLOAT3:
        compiler.parameter("attribute_index", vector_attr_index);
        compiler.add_output_converter(this,
                                      "node_raycast_attr_vector",
                                      "vector_attributes",
                                      "vector_attributes",
                                      "value",
                                      attribute_output.socket_id);
        ++vector_attr_index;
        break;
    }
  }
}
