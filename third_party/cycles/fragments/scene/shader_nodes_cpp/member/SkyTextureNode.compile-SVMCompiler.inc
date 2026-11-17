void SkyTextureNode::compile(SVMCompiler &compiler)
{
  ShaderInput *vector_in = input("Vector");
  SunSky sunsky = {};

  if (sky_type == NODE_SKY_PREETHAM) {
    sky_texture_precompute_preetham(&sunsky, sun_direction, turbidity);
  }
  else if (sky_type == NODE_SKY_HOSEK) {
    sky_texture_precompute_hosek(&sunsky, sun_direction, turbidity, ground_albedo);
  }
  else {
    sky_texture_precompute_nishita(&sunsky,
                                   sky_type == NODE_SKY_MULTIPLE_SCATTERING,
                                   sun_disc,
                                   get_sun_size(),
                                   sun_intensity,
                                   sun_elevation,
                                   sun_rotation,
                                   altitude,
                                   air_density,
                                   aerosol_density,
                                   ozone_density);
    /* Sky texture image parameters */
    ImageManager *image_manager = compiler.scene->image_manager.get();
    ImageParams impar;
    impar.interpolation = INTERPOLATION_LINEAR;
    impar.extension = EXTENSION_EXTEND;

    /* Precompute sky texture */
    if (handle.empty()) {
      unique_ptr<SkyLoader> loader = make_unique<SkyLoader>(sky_type ==
                                                                NODE_SKY_MULTIPLE_SCATTERING,
                                                            sun_elevation,
                                                            altitude,
                                                            air_density,
                                                            aerosol_density,
                                                            ozone_density);
      handle = image_manager->add_image(std::move(loader), impar);
    }
  }

  const SVMStackOffset vector_offset = tex_mapping.compile_begin(compiler, vector_in, nullptr);

  compiler.add_node(this,
                    NODE_TEX_SKY,
                    SVMNodeTexSky{
                        .sky_type = sky_type,
                        .dir_offset = vector_offset,
                        .out_offset = compiler.output("Color"),
                    });
  if (sky_type == NODE_SKY_PREETHAM || sky_type == NODE_SKY_HOSEK) {
    SVMNodeTexSkyPreethamData preetham_data = {};
    preetham_data.phi = sunsky.phi;
    preetham_data.theta = sunsky.theta;
    preetham_data.radiance_x = sunsky.radiance_x;
    preetham_data.radiance_y = sunsky.radiance_y;
    preetham_data.radiance_z = sunsky.radiance_z;
    memcpy(preetham_data.config_x, sunsky.config_x, sizeof(preetham_data.config_x));
    memcpy(preetham_data.config_y, sunsky.config_y, sizeof(preetham_data.config_y));
    memcpy(preetham_data.config_z, sunsky.config_z, sizeof(preetham_data.config_z));
    compiler.add_node_data(preetham_data);
  }
  else {
    compiler.add_node_data(SVMNodeTexSkyNishitaData{
        .pixel_bottom_x = sunsky.nishita_data[0],
        .pixel_bottom_y = sunsky.nishita_data[1],
        .pixel_bottom_z = sunsky.nishita_data[2],
        .pixel_top_x = sunsky.nishita_data[3],
        .pixel_top_y = sunsky.nishita_data[4],
        .pixel_top_z = sunsky.nishita_data[5],
        .sun_elevation = sunsky.nishita_data[6],
        .sun_rotation = sunsky.nishita_data[7],
        .angular_diameter = sunsky.nishita_data[8],
        .sun_intensity = sunsky.nishita_data[9],
        .earth_intersection_angle = sunsky.nishita_data[10],
        .texture_id = uint(handle.kernel_id()),
    });
  }

  tex_mapping.compile_end(compiler, vector_in, vector_offset);
}
