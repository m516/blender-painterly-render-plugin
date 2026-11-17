void RaycastNode::add_output_attribute_socket(const ustring attribute_name,
                                              const AttributeOutputType attribute_output_type,
                                              const ustring socket_id)
{
  const SocketType::Type type = get_socket_type(attribute_output_type);
  if (type == SocketType::UNDEFINED) {
    return;
  }

  const AttributeOutput attribute_output = {
      .attribute_name = attribute_name,
      .attribute_output_type = attribute_output_type,
      .socket_id = socket_id,
  };
  attribute_outputs_.push_back(attribute_output);

  auto socket_type = std::make_unique<SocketType>();
  socket_type->name = socket_id;
  socket_type->type = type;
  socket_type->flags = SocketType::LINKABLE;
  socket_type->ui_name = socket_id;

  auto shader_output = std::make_unique<ShaderOutput>(*socket_type.get(), this);
  outputs.push_back(std::move(shader_output));

  socket_types_.push_back(std::move(socket_type));
}
