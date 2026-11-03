/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

/* The shader node type registry of cycles_scene (card T6.4).
 *
 * NODE_DEFINE only queues X::get_node_type with NodeType::register_on_init
 * (graph/node_type.h:157-176, graph/node_type.cpp:245-259). The node types are built lazily, at
 * the first NodeType::find. A static library links a translation unit only when something
 * references it, so tools/gen_fragment_units.py defines the function below in the same translation
 * unit as every NODE_DEFINE fragment of scene/shader_nodes.cpp, and makes it call each
 * X::get_node_type(). Calling this function does two things: it keeps the shader_nodes unit in the
 * static library, and it builds every type eagerly, once. That is why the module calls it under
 * std::call_once before its first NodeType::find (src/blender/python.cpp), since the vendored
 * getter reads its cache outside its lock and a concurrent first call would race
 * (graph/node_type.h:166-175). */

#include <vector>

#include "graph/node_type.h"

CCL_NAMESPACE_BEGIN

/* The node type of every NODE_DEFINE fragment of scene/shader_nodes.cpp, in upstream order.
 * ConvertNode's types are not listed: they register through NodeType::register_on_init
 * (scene/shader_nodes.cpp:1974-1977) in the same translation unit. */
const std::vector<const NodeType *> &painterly_cycles_shader_node_types();

CCL_NAMESPACE_END
