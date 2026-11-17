/* Shim: replaces Cycles scene/sky_texture_compile.inc (no upstream file of that name: the SkyTextureNode compile
 * members that the vendored scene/shader_nodes.cpp fragments do not hold; see the comment below). This file is not a
 * translation unit: tools/gen_fragment_units.py includes it inside the generated unit of scene/shader_nodes.cpp
 * (src/cycles/fragment_units.toml, tail_includes), after the last fragment, so it may call the unit's static functions
 * (sky_texture_precompute_preetham and sky_texture_precompute_hosek, scene/shader_nodes.cpp:699-802) and needs no
 * includes of its own.
 *
 * SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The compile(SVMCompiler &) body below is upstream's scene/shader_nodes.cpp:977-1058 for the
 * NODE_SKY_PREETHAM and NODE_SKY_HOSEK types, verbatim except for the rejection of the other two
 * types, which comes first. The Nishita types (NODE_SKY_SINGLE_SCATTERING and
 * NODE_SKY_MULTIPLE_SCATTERING) need sky_texture_precompute_nishita (scene/shader_nodes.cpp:805-850),
 * a SkyLoader (scene/image_sky.h) and ImageManager::add_image(unique_ptr<ImageLoader>), none of which
 * the Painterly image manager has. Card V1X-N28 owns that branch. */

/* compile(SVMCompiler &): the Preetham and Hosek types only (upstream :977-1058, the first two
 * branches and the node data they add). Any other type throws before the compiler is touched. */
void SkyTextureNode::compile(SVMCompiler &compiler)
{
  if (sky_type != NODE_SKY_PREETHAM && sky_type != NODE_SKY_HOSEK) {
    throw std::invalid_argument(
        "sky_texture node: single and multiple scattering need card V1X-N28");
  }

  ShaderInput *vector_in = input("Vector");
  SunSky sunsky = {};

  if (sky_type == NODE_SKY_PREETHAM) {
    sky_texture_precompute_preetham(&sunsky, sun_direction, turbidity);
  }
  else {
    sky_texture_precompute_hosek(&sunsky, sun_direction, turbidity, ground_albedo);
  }

  const SVMStackOffset vector_offset = tex_mapping.compile_begin(compiler, vector_in, nullptr);

  compiler.add_node(this,
                    NODE_TEX_SKY,
                    SVMNodeTexSky{
                        .sky_type = sky_type,
                        .dir_offset = vector_offset,
                        .out_offset = compiler.output("Color"),
                    });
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

  tex_mapping.compile_end(compiler, vector_in, vector_offset);
}

/* compile(OSLCompiler &): Painterly compiles shaders with SVM only (scene/osl.h), so the method throws,
 * as image_slot_nodes.cpp does for the image nodes. Upstream's body (scene/shader_nodes.cpp:1060-1114)
 * is the same Nishita branch, so it is not vendored. */
void SkyTextureNode::compile(OSLCompiler & /*compiler*/)
{
  throw std::logic_error(
      std::string("sky_texture node \"") + name.string() +
      "\": Painterly compiles shaders with SVM only, so OSL compile is not built");
}
