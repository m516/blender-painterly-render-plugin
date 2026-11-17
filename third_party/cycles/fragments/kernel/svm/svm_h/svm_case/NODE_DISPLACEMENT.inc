      SVM_CASE(NODE_DISPLACEMENT)
      svm_node_displacement<node_feature_mask>(
          kg, sd, stack, svm_node_get<SVMNodeDisplacement>(kg, &offset));
      break;
