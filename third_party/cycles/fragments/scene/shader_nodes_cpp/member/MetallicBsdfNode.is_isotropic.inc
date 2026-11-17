bool MetallicBsdfNode::is_isotropic()
{
  /* Keep in sync with the thresholds in OSL's node_conductor_bsdf and SVM's
   * svm_node_metallic_bsdf. */
  return (!input("Anisotropy")->link && fabsf(anisotropy) <= 1e-4f);
}
