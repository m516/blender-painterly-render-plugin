void LightPathNode::compile(SVMCompiler &compiler)
{
  ShaderOutput *out;

  out = output("Is Camera Ray");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_camera,
                          .out_offset = compiler.output("Is Camera Ray"),
                      });
  }

  out = output("Is Shadow Ray");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_shadow,
                          .out_offset = compiler.output("Is Shadow Ray"),
                      });
  }

  out = output("Is Diffuse Ray");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_diffuse,
                          .out_offset = compiler.output("Is Diffuse Ray"),
                      });
  }

  out = output("Is Glossy Ray");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_glossy,
                          .out_offset = compiler.output("Is Glossy Ray"),
                      });
  }

  out = output("Is Singular Ray");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_singular,
                          .out_offset = compiler.output("Is Singular Ray"),
                      });
  }

  out = output("Is Reflection Ray");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_reflection,
                          .out_offset = compiler.output("Is Reflection Ray"),
                      });
  }

  out = output("Is Transmission Ray");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_transmission,
                          .out_offset = compiler.output("Is Transmission Ray"),
                      });
  }

  out = output("Is Volume Scatter Ray");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_volume_scatter,
                          .out_offset = compiler.output("Is Volume Scatter Ray"),
                      });
  }

  out = output("Ray Length");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_ray_length,
                          .out_offset = compiler.output("Ray Length"),
                      });
  }

  out = output("Ray Depth");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_ray_depth,
                          .out_offset = compiler.output("Ray Depth"),
                      });
  }

  out = output("Diffuse Depth");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_ray_diffuse,
                          .out_offset = compiler.output("Diffuse Depth"),
                      });
  }

  out = output("Glossy Depth");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_ray_glossy,
                          .out_offset = compiler.output("Glossy Depth"),
                      });
  }

  out = output("Transparent Depth");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_ray_transparent,
                          .out_offset = compiler.output("Transparent Depth"),
                      });
  }

  out = output("Transmission Depth");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_ray_transmission,
                          .out_offset = compiler.output("Transmission Depth"),
                      });
  }

  out = output("Portal Depth");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_LIGHT_PATH,
                      SVMNodeLightPath{
                          .path_type = NODE_LP_ray_portal,
                          .out_offset = compiler.output("Portal Depth"),
                      });
  }
}
