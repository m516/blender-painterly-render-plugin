bool MixVectorNonUniformNode::is_linear_operation()
{
  return use_clamp == false && input("Factor")->link == nullptr;
}
