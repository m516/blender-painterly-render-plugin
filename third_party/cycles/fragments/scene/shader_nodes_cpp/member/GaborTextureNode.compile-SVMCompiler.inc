void GaborTextureNode::compile(SVMCompiler &compiler)
{
  ShaderInput *vector_in = input("Vector");

  const SVMStackOffset vector_stack_offset = tex_mapping.compile_begin(
      compiler, vector_in, nullptr);
  compiler.add_node(this,
                    NODE_TEX_GABOR,
                    SVMNodeTexGabor{
                        .gabor_type = type,
                        .orientation_3d = compiler.input_float3("Orientation 3D"),
                        .scale = compiler.input_float("Scale"),
                        .frequency = compiler.input_float("Frequency"),
                        .anisotropy = compiler.input_float("Anisotropy"),
                        .orientation_2d = compiler.input_float("Orientation 2D"),
                        .coordinates = vector_stack_offset,
                        .value_offset = compiler.output("Value"),
                        .phase_offset = compiler.output("Phase"),
                        .intensity_offset = compiler.output("Intensity"),
                    });

  tex_mapping.compile_end(compiler, vector_in, vector_stack_offset);
}
