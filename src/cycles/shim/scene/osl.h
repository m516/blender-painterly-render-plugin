/* Shim: replaces Cycles scene/osl.h without OSL */

/* SPDX-FileCopyrightText: 2011-2022 Blender Foundation
 *
 * SPDX-License-Identifier: Apache-2.0 */

/* Modified by the Painterly project: OSLCompiler keeps only the members that the extracted
 * compile(OSLCompiler &) bodies use. */

#pragma once

#define PAINTERLY_SHIM_SCENE_OSL_H 1

#include "kernel/types.h"

#include "util/string.h"
#include "util/transform.h"
#include "util/types.h"

CCL_NAMESPACE_BEGIN

class ShaderNode;

/* Upstream's OSLCompiler (scene/osl.h:152-236) as Cycles builds it without WITH_OSL, reduced to
 * the members that the extracted compile(OSLCompiler &) bodies use. Each method body is the empty
 * stub of upstream's non-OSL build (scene/osl.cpp:1608-1637). Nothing constructs an OSLCompiler:
 * painterly compiles shaders with SVM only. */
class OSLCompiler {
 public:
  void add(ShaderNode * /*node*/, const char * /*name*/, bool /*isfilepath*/ = false) {}

  void parameter(ShaderNode * /*node*/, const char * /*name*/) {}

  void parameter(const char * /*name*/, const float /*f*/) {}
  void parameter_color(const char * /*name*/, const float3 /*f*/) {}
  void parameter(const char * /*name*/, const int /*f*/) {}
  void parameter(const char * /*name*/, const char * /*s*/) {}
  void parameter(const char * /*name*/, const Transform & /*tfm*/) {}
  /* Upstream scene/osl.h:182, which the vendored TangentNode::compile(OSLCompiler &) calls
   * (V1X-N19). */
  void parameter(const char * /*name*/, ustring /*str*/) {}

  /* The array forms (upstream scene/osl.h:185-186) that the vendored RGBRampNode and CurvesNode
   * OSL compile members call. Painterly compiles no OSL, so these are no-ops too. */
  void parameter_array(const char * /*name*/, const float /*f*/[], int /*arraylen*/) {}
  void parameter_color_array(const char * /*name*/, const array<packed_float3> & /*f*/) {}

  /* Upstream scene/osl.h:166-171 and :187, which the vendored RaycastNode::compile(OSLCompiler &)
   * calls (V1X-NODES batch 31). No-ops, as upstream's non-OSL build defines them
   * (scene/osl.cpp:1610-1617, :1645). */
  void add_output_converter(const ShaderNode * /*node*/,
                            string_view /*converter_name*/,
                            string_view /*node_output_parameter*/,
                            string_view /*converter_input_parameter*/,
                            string_view /*converter_output_parameter*/,
                            string_view /*shader_output_parameter*/)
  {
  }
  void parameter_string_array(const char * /*name*/, const array<ustring> & /*a*/) {}

  ShaderType output_type()
  {
    return current_type;
  }

  bool background;

 private:
  ShaderType current_type;
};

CCL_NAMESPACE_END
