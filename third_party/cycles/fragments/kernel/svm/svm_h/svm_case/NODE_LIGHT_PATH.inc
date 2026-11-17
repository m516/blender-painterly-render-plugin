      SVM_CASE(NODE_LIGHT_PATH)
      svm_node_light_path<node_feature_mask>(kg,
                                             state,
                                             sd,
                                             stack,
                                             svm_node_get<SVMNodeLightPath>(kg, &offset),
                                             path_visibility,
                                             path_flag);
      break;
