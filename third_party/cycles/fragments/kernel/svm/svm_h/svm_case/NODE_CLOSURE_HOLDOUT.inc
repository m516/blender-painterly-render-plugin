      SVM_CASE(NODE_CLOSURE_HOLDOUT)
      svm_node_closure_holdout(
          sd, stack, closure_weight, svm_node_get<SVMNodeClosureHoldout>(kg, &offset));
      break;
