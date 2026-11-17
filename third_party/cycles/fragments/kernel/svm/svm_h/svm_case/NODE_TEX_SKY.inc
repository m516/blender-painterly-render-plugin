      SVM_CASE(NODE_TEX_SKY)
      {
        const ccl_global auto &node = svm_node_get<SVMNodeTexSky>(kg, &offset);
        offset = svm_node_tex_sky(kg, sd, path_flag, stack, node, offset);
      }
      break;
