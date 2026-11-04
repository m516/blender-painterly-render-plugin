void ImageTextureNode::compile(SVMCompiler &compiler)
{
  ShaderInput *vector_in = input("Vector");
  ShaderOutput *alpha_out = output("Alpha");

  update_images(compiler);

  /* All tiles have the same metadata. */
  const ImageMetaData metadata = handle.metadata(compiler.progress);
  const bool compress_as_srgb = metadata.is_compressible_as_srgb;

  const SVMStackOffset vector_offset = tex_mapping.compile_begin(compiler, vector_in, this);
  uint flags = 0;

  if (compress_as_srgb) {
    flags |= NODE_IMAGE_COMPRESS_AS_SRGB;
  }
  if (!alpha_out->links.empty()) {
    const bool unassociate_alpha = !(ColorSpaceManager::colorspace_is_data(colorspace) ||
                                     alpha_type == IMAGE_ALPHA_CHANNEL_PACKED ||
                                     alpha_type == IMAGE_ALPHA_IGNORE);

    if (unassociate_alpha) {
      flags |= NODE_IMAGE_ALPHA_UNASSOCIATE;
    }
  }

  if (projection != NODE_IMAGE_PROJ_BOX) {
    compiler.add_node(this,
                      NODE_TEX_IMAGE,
                      SVMNodeTexImage{
                          .id = handle.kernel_id(),
                          .projection = uint(projection),
                          .flags = uint8_t(flags),
                          .co = vector_offset,
                          .out_offset = compiler.output("Color"),
                          .alpha_offset = compiler.output("Alpha"),
                      });
  }
  else {
    compiler.add_node(this,
                      NODE_TEX_IMAGE_BOX,
                      SVMNodeTexImageBox{
                          .id = handle.kernel_id(),
                          .blend = projection_blend,
                          .flags = uint8_t(flags),
                          .co = vector_offset,
                          .out_offset = compiler.output("Color"),
                          .alpha_offset = compiler.output("Alpha"),
                      });
  }

  tex_mapping.compile_end(compiler, vector_in, vector_offset);
}
