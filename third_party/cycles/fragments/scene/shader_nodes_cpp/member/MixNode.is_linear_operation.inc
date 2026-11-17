bool MixNode::is_linear_operation()
{
  switch (mix_type) {
    case NODE_MIX_BLEND:
    case NODE_MIX_ADD:
    case NODE_MIX_MUL:
    case NODE_MIX_SUB:
      break;
    default:
      return false;
  }
  return use_clamp == false && input("Factor")->link == nullptr;
}
