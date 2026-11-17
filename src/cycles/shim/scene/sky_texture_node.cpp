/* Shim: replaces Cycles scene/sky_texture_node.cpp (no upstream file: the SkyTextureNode member
 * that vendored scene/shader_nodes.cpp does not define; see the comment below) */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* V1X-NODES batch 28: SkyTextureNode::compile(OSLCompiler &) is not vendored. Its upstream body
 * (scene/shader_nodes.cpp:1060-1114) reads compiler.scene and calls parameter_texture(), which the
 * shim OSLCompiler (scene/osl.h) does not have. Painterly compiles shaders with SVM only, so the
 * method throws, as the image-slot nodes' does (image_slot_nodes.cpp), and a call cannot silently
 * produce no code. */

#include "scene/shader_nodes.h"

#include <stdexcept>
#include <string>

#include "scene/osl.h"

CCL_NAMESPACE_BEGIN

void SkyTextureNode::compile(OSLCompiler & /*compiler*/)
{
  throw std::logic_error(
      "sky_texture node " + name.string() +
      ": Painterly compiles shaders with SVM only, so OSL compile is not built");
}

CCL_NAMESPACE_END
