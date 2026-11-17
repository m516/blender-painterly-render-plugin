      SVM_CASE(NODE_RAYCAST)
      {
        const ccl_global auto &node = svm_node_get<SVMNodeRaycast>(kg, &offset);
        offset = svm_node_raycast<node_feature_mask>(kg, state, sd, stack, node, offset);
      }
      break;
