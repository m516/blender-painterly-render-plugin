bool MixColorNode::is_linear_operation()
{
  switch (blend_type) {
    case NODE_MIX_BLEND:
    case NODE_MIX_ADD:
    case NODE_MIX_MUL:
    case NODE_MIX_SUB:
      break;
    default:
      return false;
  }
  return use_clamp == false && use_clamp_result == false && input("Factor")->link == nullptr;
}
