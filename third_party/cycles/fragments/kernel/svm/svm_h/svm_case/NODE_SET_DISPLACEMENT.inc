      SVM_CASE(NODE_SET_DISPLACEMENT)
      svm_node_set_displacement<node_feature_mask>(
          sd, stack, svm_node_get<SVMNodeSetDisplacement>(kg, &offset));
      break;
