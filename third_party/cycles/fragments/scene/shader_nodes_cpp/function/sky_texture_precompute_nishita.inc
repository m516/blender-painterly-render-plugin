static void sky_texture_precompute_nishita(SunSky *sunsky,
                                           bool multiple_scattering,
                                           bool sun_disc,
                                           const float sun_size,
                                           const float sun_intensity,
                                           const float sun_elevation,
                                           const float sun_rotation,
                                           const float altitude,
                                           const float air_density,
                                           const float aerosol_density,
                                           const float ozone_density)
{
  /* Sample 2 Sun pixels */
  float pixel_bottom[3];
  float pixel_top[3];

  if (multiple_scattering) {
    SKY_multiple_scattering_precompute_sun(sun_elevation,
                                           sun_size,
                                           altitude,
                                           air_density,
                                           aerosol_density,
                                           ozone_density,
                                           pixel_bottom,
                                           pixel_top);
  }
  else {
    SKY_single_scattering_precompute_sun(
        sun_elevation, sun_size, altitude, air_density, aerosol_density, pixel_bottom, pixel_top);
  }

  float earth_intersection_angle = SKY_earth_intersection_angle(altitude);

  /* Send data to sky.h */
  sunsky->nishita_data[0] = pixel_bottom[0];
  sunsky->nishita_data[1] = pixel_bottom[1];
  sunsky->nishita_data[2] = pixel_bottom[2];
  sunsky->nishita_data[3] = pixel_top[0];
  sunsky->nishita_data[4] = pixel_top[1];
  sunsky->nishita_data[5] = pixel_top[2];
  sunsky->nishita_data[6] = sun_elevation;
  sunsky->nishita_data[7] = sun_rotation;
  sunsky->nishita_data[8] = sun_disc ? sun_size : -1.0f;
  sunsky->nishita_data[9] = sun_intensity;
  sunsky->nishita_data[10] = -earth_intersection_angle;
}
