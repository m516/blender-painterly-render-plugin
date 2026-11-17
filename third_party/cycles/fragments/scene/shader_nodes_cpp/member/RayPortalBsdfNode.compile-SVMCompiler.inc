void RayPortalBsdfNode::compile(SVMCompiler &compiler)
{
  BsdfNode::compile(compiler,
                    SVMNodeRayPortalBsdfData{
                        .direction = compiler.input_float3("Direction"),
                        .position_offset = compiler.input_link("Position"),
                    });
}
