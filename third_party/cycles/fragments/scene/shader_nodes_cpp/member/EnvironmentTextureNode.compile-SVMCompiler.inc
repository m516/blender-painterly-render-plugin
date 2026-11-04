void EnvironmentTextureNode::compile(SVMCompiler &compiler)
{
  ShaderInput *vector_in = input("Vector");

  update_images(compiler);

  const ImageMetaData metadata = handle.metadata(compiler.progress);
  const bool compress_as_srgb = metadata.is_compressible_as_srgb;

  const SVMStackOffset vector_offset = tex_mapping.compile_begin(compiler, vector_in, this);
  uint flags = 0;

  if (compress_as_srgb) {
    flags |= NODE_IMAGE_COMPRESS_AS_SRGB;
  }

  compiler.add_node(this,
                    NODE_TEX_ENVIRONMENT,
                    SVMNodeTexEnvironment{
                        .id = handle.kernel_id(),
                        .projection = projection,
                        .flags = uint8_t(flags),
                        .co = vector_offset,
                        .out_offset = compiler.output("Color"),
                        .alpha_offset = compiler.output("Alpha"),
                    });

  tex_mapping.compile_end(compiler, vector_in, vector_offset);
}
