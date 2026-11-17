/* Shim: replaces Cycles scene/light.cpp with its IES part only (scene/light.cpp:1533-1657); see
 * light.h. */

/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

#include "scene/light.h"

#include <stdexcept>

#include "util/ies.h"
#include "util/math_base.h"

CCL_NAMESPACE_BEGIN

int LightManager::add_ies(const string &text)
{
  for (size_t slot = 0; slot < slots_.size(); slot++) {
    if (slots_[slot].text == text) {
      return int(slot);
    }
  }

  Slot added;
  added.text = text;
  /* IESFile::load parses and processes the text (util/ies.cpp:20-28); a failure leaves no table,
   * which is the invalid slot. */
  IESFile file;
  if (file.load(text)) {
    added.valid = true;
    added.packed.resize(file.packed_size());
    file.pack(added.packed.data());
  }
  slots_.push_back(std::move(added));
  return int(slots_.size()) - 1;
}

bool LightManager::ies_is_valid(const int slot) const
{
  if (slot < 0 || slot >= int(slots_.size())) {
    throw std::invalid_argument("LightManager::ies_is_valid: slot " + std::to_string(slot) +
                                " is not one add_ies returned");
  }
  return slots_[size_t(slot)].valid;
}

int LightManager::slot_count() const
{
  return int(slots_.size());
}

int LightManager::absent_slot()
{
  absent_read_ = true;
  return int(slots_.size());
}

std::vector<float> LightManager::device_table() const
{
  /* No slot and no read of the absent slot: Cycles allocates nothing (device_update_ies,
   * light.cpp:1631). */
  if (slots_.empty() && !absent_read_) {
    return {};
  }
  /* The offset table: one entry per slot and the invalid table after them. */
  const int num_entries = int(slots_.size()) + 1;
  int packed_size = 0;
  for (const Slot &slot : slots_) {
    packed_size += int(slot.packed.size());
  }
  std::vector<float> data(size_t(num_entries) + size_t(packed_size));

  int offset = num_entries;
  for (size_t i = 0; i < slots_.size(); i++) {
    const Slot &slot = slots_[i];
    if (slot.packed.empty()) {
      data[i] = __int_as_float(-1);
    }
    else {
      data[i] = __int_as_float(offset);
      for (size_t j = 0; j < slot.packed.size(); j++) {
        data[size_t(offset) + j] = slot.packed[j];
      }
      offset += int(slot.packed.size());
    }
  }
  data[slots_.size()] = __int_as_float(-1);
  return data;
}

void LightManager::clear()
{
  slots_.clear();
  absent_read_ = false;
}

CCL_NAMESPACE_END
