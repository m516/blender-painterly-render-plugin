/* Shim: replaces Cycles scene/ies_light_node.cpp (no upstream file: the IESLightNode members that
 * scene/shader_nodes.cpp defines through the LightManager of Cycles' file loader, for Painterly's
 * Scene.add_ies, V1X-NODES batch 29). The constructor, NODE_DEFINE and SVM compile are vendored
 * (scene/shader_nodes.cpp:1406-1477). */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

/* The slot. Cycles' get_slot() (scene/shader_nodes.cpp:1446-1458) asks the LightManager for the
 * slot of the node's text or file. Painterly's binding gives the slot instead (set_ies_slot, the
 * `ies_slot` parameter of add_shader, which the add-on takes from Scene.add_ies), so the slot is
 * already set, and get_slot() needs no LightManager lookup. A node with no slot reads the invalid
 * table after the last slot: 100 times Strength (kernel/util/ies.h:65-66), the correction in
 * docs/proposals/binding-revision-3-ies.md. The destructor has nothing to release (remove_ies),
 * since a slot lives until clear(). */

#include "scene/shader_nodes.h"

#include <stdexcept>
#include <string>

#include "scene/light.h"
#include "scene/osl.h"

CCL_NAMESPACE_BEGIN

void IESLightNode::get_slot()
{
  if (slot == -1) {
    if (light_manager == nullptr) {
      throw std::logic_error("ies_light node " + name.string() +
                             ": compiled without a light manager");
    }
    slot = light_manager->absent_slot();
  }
}

IESLightNode::~IESLightNode() {}

ShaderNode *IESLightNode::clone(ShaderGraph *graph) const
{
  IESLightNode *node = graph->create_node<IESLightNode>(*this);
  node->light_manager = nullptr;
  return node;
}

void IESLightNode::compile(OSLCompiler & /*compiler*/)
{
  throw std::logic_error(
      "ies_light node " + name.string() +
      ": Painterly compiles shaders with SVM only, so OSL compile is not built");
}

void set_ies_light_slot(ShaderNode &node, int slot)
{
  if (node.type != IESLightNode::get_node_type()) {
    throw std::invalid_argument("node \"" + node.name.string() +
                                "\" is not an IES light node, so it takes no ies_slot");
  }
  static_cast<IESLightNode &>(node).set_ies_slot(slot);
}

CCL_NAMESPACE_END
