void ParticleInfoNode::compile(SVMCompiler &compiler)
{
  ShaderOutput *out;

  out = output("Index");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_PARTICLE_INFO,
                      SVMNodeParticleInfo{
                          .info_type = NODE_INFO_PAR_INDEX,
                          .out_offset = compiler.output("Index"),
                      });
  }

  out = output("Random");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_PARTICLE_INFO,
                      SVMNodeParticleInfo{
                          .info_type = NODE_INFO_PAR_RANDOM,
                          .out_offset = compiler.output("Random"),
                      });
  }

  out = output("Age");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_PARTICLE_INFO,
                      SVMNodeParticleInfo{
                          .info_type = NODE_INFO_PAR_AGE,
                          .out_offset = compiler.output("Age"),
                      });
  }

  out = output("Lifetime");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_PARTICLE_INFO,
                      SVMNodeParticleInfo{
                          .info_type = NODE_INFO_PAR_LIFETIME,
                          .out_offset = compiler.output("Lifetime"),
                      });
  }

  out = output("Location");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_PARTICLE_INFO,
                      SVMNodeParticleInfo{
                          .info_type = NODE_INFO_PAR_LOCATION,
                          .out_offset = compiler.output("Location"),
                      });
  }

  /* quaternion data is not yet supported by Cycles */
#if 0
  out = output("Rotation");
  if (!out->links.empty()) {
    compiler.add_node(this, NODE_PARTICLE_INFO,
        SVMNodeParticleInfo{
        .info_type = NODE_INFO_PAR_ROTATION,
        .out_offset = compiler.output("Rotation"),
    });
  }
#endif

  out = output("Size");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_PARTICLE_INFO,
                      SVMNodeParticleInfo{
                          .info_type = NODE_INFO_PAR_SIZE,
                          .out_offset = compiler.output("Size"),
                      });
  }

  out = output("Velocity");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_PARTICLE_INFO,
                      SVMNodeParticleInfo{
                          .info_type = NODE_INFO_PAR_VELOCITY,
                          .out_offset = compiler.output("Velocity"),
                      });
  }

  out = output("Angular Velocity");
  if (!out->links.empty()) {
    compiler.add_node(this,
                      NODE_PARTICLE_INFO,
                      SVMNodeParticleInfo{
                          .info_type = NODE_INFO_PAR_ANGULAR_VELOCITY,
                          .out_offset = compiler.output("Angular Velocity"),
                      });
  }
}
