      SVM_CASE(NODE_SET_BUMP)
      svm_node_set_bump<node_feature_mask>(
          kg, sd, stack, svm_node_get<SVMNodeSetBump>(kg, &offset));
      break;
