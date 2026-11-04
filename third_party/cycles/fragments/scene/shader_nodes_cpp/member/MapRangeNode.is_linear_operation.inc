bool MapRangeNode::is_linear_operation()
{
  if (range_type != NODE_MAP_RANGE_LINEAR) {
    return false;
  }
  return input("To Min")->link == nullptr && input("To Max")->link == nullptr &&
         input("To Min")->link == nullptr && input("To Max")->link == nullptr;
}
