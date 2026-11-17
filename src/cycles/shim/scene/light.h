/* Shim: replaces Cycles scene/light.h with the one part of LightManager that Painterly uses, the
 * IES slots (V1X-NODES batch 29). The vendored scene/light.cpp is not built: its LightManager also
 * keeps the lights, the background sampling and the device update of the light tree, which
 * Painterly does not have. */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#pragma once

#define PAINTERLY_SHIM_SCENE_LIGHT_H 1

#include <vector>

#include "util/string.h"

CCL_NAMESPACE_BEGIN

class ShaderNode;

/* Painterly (V1X-NODES batch 29): sets the slot of an ies_light node (the `ies_slot` parameter of
 * add_shader). Throws std::invalid_argument for a node that is not an IES light node. Defined in
 * ies_light_node.cpp. The range of the slot is checked by the caller
 * (PainterlyScene::ies_is_valid). */
void set_ies_light_slot(ShaderNode &node, int slot);

/* The IES slots of Cycles' LightManager (scene/light.h:240-299, scene/light.cpp:1533-1657),
 * without the rest of the manager. Cycles keys a slot by a hash of the text and shares it between
 * users (add_ies, light.cpp:1551-1589); Painterly keys it by the bytes themselves, so two equal
 * texts share one slot, which is the same rule. A slot whose text is empty or does not parse is
 * invalid: its table is packed as an offset of -1 (device_update_ies, light.cpp:1643-1652).
 *
 * The device table is the one of device_update_ies: one offset per slot, then the packed tables.
 * One more entry follows the slots, the invalid table, which an ies_light node with no `ies_slot`
 * reads (absent_slot): Cycles reads 100 * Strength there (kernel/util/ies.h:65-66). */
class LightManager {
 public:
  /* The slot of `text` (the raw bytes of an IES file), which is the index of the first slot with
   * equal bytes or else the next one. An empty or unparsable text takes an invalid slot. */
  int add_ies(const string &text);

  /* True when the slot's table parsed. The caller checks the range (PainterlyScene::ies_is_valid).
   */
  bool ies_is_valid(int slot) const;

  /* The number of slots that add_ies has returned since the last clear(). */
  int slot_count() const;

  /* The slot an ies_light node reads when it has none: the invalid table after the last slot.
   * Reading it records that the table is needed (absent_read_). */
  int absent_slot();

  /* The device table (device_update_ies, scene/light.cpp:1611-1657). With no slot it is empty, as
   * Cycles leaves the array unallocated (light.cpp:1631), unless an ies_light node has read the
   * absent slot since the last clear(); then the invalid table is the only entry. */
  std::vector<float> device_table() const;

  /* Removes every slot. */
  void clear();

 private:
  struct Slot {
    string text;
    bool valid = false;
    /* The packed table of IESFile::pack, empty when the text is invalid. */
    std::vector<float> packed;
  };
  std::vector<Slot> slots_;
  /* True once absent_slot has been read since the last clear(): the invalid table is then uploaded
   * even with no slot. */
  bool absent_read_ = false;
};

CCL_NAMESPACE_END
