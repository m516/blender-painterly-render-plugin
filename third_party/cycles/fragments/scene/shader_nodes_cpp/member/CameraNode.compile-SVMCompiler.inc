void CameraNode::compile(SVMCompiler &compiler)
{
  compiler.add_node(this,
                    NODE_CAMERA,
                    SVMNodeCamera{
                        .vector_offset = compiler.output("View Vector"),
                        .zdepth_offset = compiler.output("View Z Depth"),
                        .distance_offset = compiler.output("View Distance"),
                    });
}
