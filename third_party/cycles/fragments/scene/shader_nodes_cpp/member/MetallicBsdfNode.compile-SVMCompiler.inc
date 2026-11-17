void MetallicBsdfNode::compile(SVMCompiler &compiler)
{
  compiler.add_bsdf_node(
      SVMNodeClosureBsdf{
          .closure_type = fresnel_type,
          .mix_weight_offset = compiler.closure_mix_weight_offset(),
      },
      SVMNodeMetallicBsdfData{
          .distribution = distribution,
          .base_ior = fresnel_type == CLOSURE_BSDF_PHYSICAL_CONDUCTOR ?
                          compiler.input_float3("IOR") :
                          compiler.input_float3("Base Color"),
          .edge_tint_k = fresnel_type == CLOSURE_BSDF_PHYSICAL_CONDUCTOR ?
                             compiler.input_float3("Extinction") :
                             compiler.input_float3("Edge Tint"),
          .roughness = compiler.input_float("Roughness"),
          .anisotropy = compiler.input_float("Anisotropy"),
          .rotation = compiler.input_float("Rotation"),
          .thin_film_thickness = compiler.input_float("Thin Film Thickness"),
          .thin_film_ior = compiler.input_float("Thin Film IOR"),
          .normal_offset = compiler.input_link("Normal"),
          .tangent_offset = compiler.input_link("Tangent"),
      });
}
