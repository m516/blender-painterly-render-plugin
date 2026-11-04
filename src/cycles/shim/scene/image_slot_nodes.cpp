/* Shim: replaces Cycles scene/image_slot_nodes.cpp (no upstream file: the image-slot members
 * that vendored scene/shader_nodes.cpp does not define; see the comment below) */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The members of ImageTextureNode and EnvironmentTextureNode that the vendored fragments do not
 * define (M6b N10, the ruling "after the first run" and the ruling "at approval").
 *
 * Upstream's update_images() of both classes calls image_manager->add_image(filename, ...) (the
 * file loader), the texture cache and the UDIM tiles (scene/shader_nodes.cpp:406-430, :611-622),
 * none of which the in-memory shim has. Painterly adds every image through Scene.add_image, which
 * sets the node's handle before the device update (PainterlyScene::image_handle, the binding's
 * `image` parameter), so an empty handle is an error, and a set handle needs nothing more: no
 * image has tiles or mipmaps, so no derivatives are needed (T6.8 decision 2).
 *
 * compile(OSLCompiler &) is not vendored either: its upstream body calls the same loader and the
 * tile culling (scene/shader_nodes.cpp:487-531, :654-674). Painterly compiles shaders with SVM
 * only (scene/osl.h), so the method is defined to throw, which keeps a call from silently
 * producing no code. */

#include "scene/shader_nodes.h"

#include <stdexcept>
#include <string>

#include "scene/osl.h"
#include "scene/svm.h"

CCL_NAMESPACE_BEGIN

namespace {

/* The error of an image node whose handle is empty: the caller must add the image through
 * Scene.add_image and set it with the binding's `image` parameter (add_shader). */
[[noreturn]] void throw_empty_handle(const ShaderNode *node, const char *what)
{
  throw std::runtime_error(std::string(what) + " \"" + node->name.string() +
                           "\" has no image handle: add its image with Scene.add_image and give "
                           "the node that index as its `image` parameter");
}

[[noreturn]] void throw_osl_not_built(const ShaderNode *node, const char *what)
{
  throw std::logic_error(
      std::string(what) + " \"" + node->name.string() +
      "\": Painterly compiles shaders with SVM only, so OSL compile is not built");
}

}  // namespace

void set_image_slot_handle(ShaderNode &node, const ImageHandle &handle)
{
  if (node.special_type != SHADER_SPECIAL_TYPE_IMAGE_SLOT) {
    throw std::invalid_argument("node \"" + node.name.string() +
                                "\" is not an image node, so it takes no image");
  }
  static_cast<ImageSlotTextureNode &>(node).handle = handle;
}

void ImageTextureNode::update_images(const SVMCompiler & /*compiler*/)
{
  if (handle.empty()) {
    throw_empty_handle(this, "image_texture node");
  }
}

void ImageTextureNode::compile(OSLCompiler & /*compiler*/)
{
  throw_osl_not_built(this, "image_texture node");
}

void EnvironmentTextureNode::update_images(const SVMCompiler & /*compiler*/)
{
  if (handle.empty()) {
    throw_empty_handle(this, "environment_texture node");
  }
}

void EnvironmentTextureNode::compile(OSLCompiler & /*compiler*/)
{
  throw_osl_not_built(this, "environment_texture node");
}

CCL_NAMESPACE_END
