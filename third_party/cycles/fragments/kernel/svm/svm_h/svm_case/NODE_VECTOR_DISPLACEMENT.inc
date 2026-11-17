      SVM_CASE(NODE_VECTOR_DISPLACEMENT)
      svm_node_vector_displacement<node_feature_mask>(
          kg, sd, stack, svm_node_get<SVMNodeVectorDisplacement>(kg, &offset));
      break;
