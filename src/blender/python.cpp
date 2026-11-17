/* SPDX-FileCopyrightText: 2026 The Painterly Authors
 * SPDX-License-Identifier: GPL-3.0-or-later */

// Native core of the Painterly render engine: the nanobind module _painterly. Every public name,
// argument, default, shape and dtype is the contract of src/blender/_painterly.pyi (T3.15); this
// file implements it and never changes it. The conversions below are the thin layer between
// Python objects and the host classes PainterlyScene (painterly/scene/scene.h) and
// PainterlySession (painterly/session/session.h), which are the C++ classes the Python `Scene` and
// `Session` bind.

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
// std::string <-> Python str. Without this caster nanobind raises std::bad_cast
// when the dict is filled.
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/vector.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <limits>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <variant>
#include <vector>

#include "cycles/shader_node_registry.h"
#include "graph/node.h"
#include "graph/node_type.h"
#include "kernel/types.h"
#include "painterly/integrator/buffers.h"
#include "painterly/kernel/sample/sampler.h"
#include "painterly/kernel/types.h"
#include "painterly/scene/integrator.h"
#include "painterly/scene/scene.h"
#include "painterly/session/session.h"
#include "painterly/util/math_double3.h"
#include "painterly/util/types_double3.h"
#include "scene/image.h"
#include "scene/light.h"
#include "scene/shader_graph.h"
#include "selftest.h"
#include "util/transform.h"

namespace nb = nanobind;

#define PAINTERLY_STR_(x) #x
#define PAINTERLY_STR(x) PAINTERLY_STR_(x)

// The compiler string is "<id> <version>", for example "GCC 13.3.0". Clang also defines __GNUC__,
// so __clang__ is tested first. Apple's Clang defines __apple_build_version__ and is reported as
// AppleClang.
#if defined(__clang__)
#  if defined(__apple_build_version__)
#    define PAINTERLY_COMPILER_ID "AppleClang"
#  else
#    define PAINTERLY_COMPILER_ID "Clang"
#  endif
#  define PAINTERLY_COMPILER_VERSION \
    PAINTERLY_STR(__clang_major__) \
    "." PAINTERLY_STR(__clang_minor__) "." PAINTERLY_STR(__clang_patchlevel__)
#elif defined(__GNUC__)
#  define PAINTERLY_COMPILER_ID "GCC"
#  define PAINTERLY_COMPILER_VERSION \
    PAINTERLY_STR(__GNUC__) \
    "." PAINTERLY_STR(__GNUC_MINOR__) "." PAINTERLY_STR(__GNUC_PATCHLEVEL__)
#elif defined(_MSC_VER)
#  define PAINTERLY_COMPILER_ID "MSVC"
#  define PAINTERLY_COMPILER_VERSION PAINTERLY_STR(_MSC_FULL_VER)
#else
#  error \
      "unknown compiler: add a branch for its id and version to PAINTERLY_COMPILER in python.cpp"
#endif
#define PAINTERLY_COMPILER PAINTERLY_COMPILER_ID " " PAINTERLY_COMPILER_VERSION

// NDEBUG is the standard C/C++ switch for optimised builds (CMake Release sets it).
#if defined(NDEBUG)
#  define PAINTERLY_BUILD_TYPE "Release"
#else
#  define PAINTERLY_BUILD_TYPE "Debug"
#endif

CCL_NAMESPACE_BEGIN

namespace {

// ---------------------------------------------------------------------------------------------
// version_info and selftest
// ---------------------------------------------------------------------------------------------

nb::dict version_info()
{
  // Py_LIMITED_API is defined by nanobind's STABLE_ABI option.
#if defined(Py_LIMITED_API)
  const bool stable_abi = true;
#else
  const bool stable_abi = false;
#endif

  nb::dict info;
  info["version"] = PAINTERLY_VERSION;
  info["compiler"] = PAINTERLY_COMPILER;
  info["build_type"] = PAINTERLY_BUILD_TYPE;
  info["stable_abi"] = stable_abi;
  return info;
}

nb::dict selftest()
{
  const painterly::SelftestResult result = painterly::selftest_embree();
  nb::dict info;
  info["embree_version"] = result.embree_version;
  info["tasking_system"] = result.tasking_system;
  info["hit"] = result.hit;
  info["t"] = result.t;
  info["prim_id"] = result.prim_id;
  return info;
}

// ---------------------------------------------------------------------------------------------
// integrator_sockets(): the NodeType socket data merged with painterly_integrator_ui_info()
// ---------------------------------------------------------------------------------------------

// The pyi's SocketInfo["type"] spelling of a NodeType socket type. The pyi's literal list is
// "boolean", "int", "uint", "float", "enum", "vector", and PainterlyIntegrator uses exactly these
// six (painterly/scene/integrator.h).
const char *socket_type_name(const SocketType::Type type)
{
  switch (type) {
    case SocketType::BOOLEAN:
      return "boolean";
    case SocketType::INT:
      return "int";
    case SocketType::UINT:
      return "uint";
    case SocketType::FLOAT:
      return "float";
    case SocketType::ENUM:
      return "enum";
    case SocketType::VECTOR:
      return "vector";
    default:
      throw std::runtime_error("integrator_sockets: unsupported socket type " +
                               SocketType::type_name(type).string());
  }
}

// The identifier of an enum value, looked up in the socket's own items (graph/node_enum.h maps
// value -> identifier).
std::string enum_identifier(const NodeEnum &values, const int value, const std::string &what)
{
  for (auto it = values.begin(); it != values.end(); ++it) {
    if (it->second == value) {
      return it->first.string();
    }
  }
  throw std::runtime_error(what + ": enum value " + std::to_string(value) +
                           " is not one of the socket's items");
}

// The socket's default, converted by its type: bool, int, float, the enum identifier string, or
// the (x, y, z) tuple of a vector. The NodeType stores the default as a pointer to a static of the
// socket's own type (graph/node_type.h, the SOCKET_* macros), which is what the casts read.
nb::object socket_default(const SocketType &socket)
{
  switch (socket.type) {
    case SocketType::BOOLEAN:
      return nb::bool_(*static_cast<const bool *>(socket.default_value));
    case SocketType::INT:
      return nb::int_(*static_cast<const int *>(socket.default_value));
    case SocketType::UINT:
      return nb::int_(*static_cast<const uint *>(socket.default_value));
    case SocketType::FLOAT:
      return nb::float_(*static_cast<const float *>(socket.default_value));
    case SocketType::ENUM:
      return nb::str(enum_identifier(*socket.enum_values,
                                     *static_cast<const int *>(socket.default_value),
                                     "integrator_sockets")
                         .c_str());
    case SocketType::VECTOR: {
      const float3 value = *static_cast<const float3 *>(socket.default_value);
      return nb::make_tuple(nb::float_(value.x), nb::float_(value.y), nb::float_(value.z));
    }
    default:
      throw std::runtime_error("integrator_sockets: unsupported socket type " +
                               SocketType::type_name(socket.type).string());
  }
}

// A std::optional<double> limit as a Python float or None (painterly/scene/integrator.h, D17).
nb::object socket_limit(const std::optional<double> &limit)
{
  if (!limit.has_value()) {
    return nb::none();
  }
  return nb::float_(*limit);
}

// The enum items in C++ value order (D16). NodeEnum iterates its hash map, which is not the C++
// value order, so the items are sorted by their integer value.
std::vector<std::string> socket_enum_items(const SocketType &socket)
{
  std::vector<std::pair<int, std::string>> keyed;
  const NodeEnum &values = *socket.enum_values;
  for (auto it = values.begin(); it != values.end(); ++it) {
    keyed.emplace_back(it->second, it->first.string());
  }
  std::sort(keyed.begin(), keyed.end());
  std::vector<std::string> items;
  items.reserve(keyed.size());
  for (const auto &entry : keyed) {
    items.push_back(entry.second);
  }
  return items;
}

nb::list integrator_sockets()
{
  const NodeType *type = PainterlyIntegrator::get_node_type();
  const std::vector<PainterlySocketUIInfo> &ui_info = painterly_integrator_ui_info();

  nb::list sockets;
  for (const SocketType &socket : type->inputs) {
    // One UI entry per socket, in socket order (painterly/scene/integrator.h; a doctest asserts
    // it). The lookup is by name, so a reordering cannot silently pair the wrong texts.
    const PainterlySocketUIInfo *ui = nullptr;
    for (const PainterlySocketUIInfo &entry : ui_info) {
      if (socket.name == ustring(entry.name)) {
        ui = &entry;
        break;
      }
    }
    if (ui == nullptr) {
      throw std::runtime_error("integrator_sockets: no UI info for socket " +
                               socket.name.string());
    }

    nb::list enum_items;
    if (socket.type == SocketType::ENUM) {
      for (const std::string &item : socket_enum_items(socket)) {
        enum_items.append(item);
      }
    }

    nb::dict info;
    info["name"] = socket.name.string();
    info["type"] = socket_type_name(socket.type);
    info["default"] = socket_default(socket);
    info["enum_items"] = enum_items;
    info["min"] = socket_limit(ui->min);
    info["max"] = socket_limit(ui->max);
    info["soft_min"] = socket_limit(ui->soft_min);
    info["soft_max"] = socket_limit(ui->soft_max);
    info["ui_name"] = ui->ui_name;
    info["description"] = ui->description;
    info["group"] = ui->group;
    sockets.append(info);
  }
  return sockets;
}

// ---------------------------------------------------------------------------------------------
// Value conversion by socket type (Scene.set_integrator / Scene.get_integrator)
// ---------------------------------------------------------------------------------------------

// The exception a wrong Python type raises. Scene.set_integrator raises ValueError for every bad
// knob, its wrong types included (card T3.15 line 24: "raises ValueError on unknown names, wrong
// types, enum identifiers that are not in the socket's items, and values that break a kernel
// precondition"; src/blender/_painterly.pyi:125; Opus ruling R44, 2026-10-22). Every other Scene
// method keeps TypeError, which card line 30 allows for its array checks.
enum class WrongTypeError {
  TYPE_ERROR,
  VALUE_ERROR,
};

// Raise `message` as the wrong-type exception `wrong_type`. The message is the same either way, so
// the wording of a rejected knob does not depend on which exception type it is raised as.
[[noreturn]] void throw_wrong_type(const std::string &message, const WrongTypeError wrong_type)
{
  if (wrong_type == WrongTypeError::VALUE_ERROR) {
    throw nb::value_error(message.c_str());
  }
  throw nb::type_error(message.c_str());
}

// The same, for a conversion that failed with a Python exception pending: `message` becomes the
// wrong-type exception, and the pending exception becomes its cause (__cause__) and its context,
// as `raise ... from ...` does. The message is unchanged; the cause keeps what Python said, such
// as the OverflowError of an integer too large for a double or the exception a user's __float__
// raised, which a bare PyErr_Clear() discarded (TQ.3 F18).
[[noreturn]] void throw_wrong_type_chained(const std::string &message,
                                           const WrongTypeError wrong_type)
{
  nb::python_error cause;
  nb::raise_from(cause,
                 wrong_type == WrongTypeError::VALUE_ERROR ? PyExc_ValueError : PyExc_TypeError,
                 "%s",
                 message.c_str());
}

// A Python real number as a C double, exactly as PyFloat_AsDouble converts one: any object with
// __float__ (int, float and numpy scalars included) is accepted. The pyi types the knobs by
// socket, never by a strict PyFloat_Check, because T3.16 and T4.3 pass numpy float32 scalars and
// ints. `wrong_type` is the exception a non-real raises; Scene.set_integrator passes
// VALUE_ERROR, every other caller takes the TypeError default.
double as_real(nb::handle value,
               const std::string &what,
               const WrongTypeError wrong_type = WrongTypeError::TYPE_ERROR)
{
  const double converted = PyFloat_AsDouble(value.ptr());
  if (converted == -1.0 && PyErr_Occurred()) {
    throw_wrong_type_chained(what + " must be a real number", wrong_type);
  }
  return converted;
}

// A Python integer through __index__ (int, numpy integers and anything else with __index__), as a
// C long long. A bool is not an integer here: it is a wrong type for every int socket.
long long as_integer(nb::handle value,
                     const std::string &what,
                     const WrongTypeError wrong_type = WrongTypeError::TYPE_ERROR)
{
  if (PyBool_Check(value.ptr())) {
    throw_wrong_type(what + " must be an int, not a bool", wrong_type);
  }
  PyObject *indexed = PyNumber_Index(value.ptr());
  if (indexed == nullptr) {
    throw_wrong_type_chained(what + " must be an int", wrong_type);
  }
  const nb::object owned = nb::steal(indexed);
  const long long converted = PyLong_AsLongLong(owned.ptr());
  if (converted == -1 && PyErr_Occurred()) {
    throw_wrong_type_chained(what + " is out of range", WrongTypeError::VALUE_ERROR);
  }
  return converted;
}

// The three kernel preconditions of painterly/kernel/types.h (T3.15, T3.20). Every other range is
// a UI limit (T3.13), not a behaviour, so it is not checked here.
void check_integrator_precondition(const std::string &name, const long long value)
{
  if (name == "lane_length" && value < 1) {
    throw nb::value_error("set_integrator: lane_length must be >= 1");
  }
  // SPEC §3: K0 has PAINTERLY_K0_BITS = 22 bits (painterly/kernel/sample/sampler.h), and `1u << q`
  // is undefined from q = 32, so the phase lock accepts 0…22 and nothing else.
  if (name == "k0_phase_lock_bits" && (value < 0 || value > PAINTERLY_K0_BITS)) {
    // The range in the message is PAINTERLY_K0_BITS itself, so the text cannot drift from the
    // check above it.
    throw nb::value_error(
        ("set_integrator: k0_phase_lock_bits must be in 0…" + std::to_string(PAINTERLY_K0_BITS))
            .c_str());
  }
  // T3.20: the oracle's --max-depth is N >= 1, and PainterlyPathTrace throws below it.
  if (name == "max_depth" && value < 1) {
    throw nb::value_error("set_integrator: max_depth must be >= 1");
  }
  // SPEC §6, §8: the transparent budget is N >= 0.
  if (name == "transparent_max_depth" && value < 0) {
    throw nb::value_error("set_integrator: transparent_max_depth must be >= 0");
  }
}

// One knob of a set_integrator call, converted but not yet stored. set_integrator looks up and
// converts every knob of the call before it stores any, so a call that raises changes nothing
// (M3-FIX-T3.15a, Do: "Look up and convert every knob before setting any, so a call that raises
// changes nothing").
struct StagedKnob {
  const SocketType *socket;
  // The converted value, read back by the socket's type: bool for BOOLEAN, int for INT and ENUM,
  // uint for UINT, float for FLOAT, float3 for VECTOR.
  std::variant<bool, int, uint, float, float3> value;
};

// One socket value from Python, converted by the socket's type and appended to `staged`. The type
// table is the pyi's: a boolean is a bool, an int/uint an integer, a float any real number stored
// as float32, an enum an identifier string of the socket's items, a vector a 3-sequence of reals.
// Every failure is a ValueError (R44).
void stage_socket_from_python(std::vector<StagedKnob> &staged,
                              const SocketType &socket,
                              nb::handle value)
{
  const std::string name = socket.name.string();
  const std::string what = "set_integrator: " + name;
  switch (socket.type) {
    case SocketType::BOOLEAN:
      // bool only: the check is the type, not the truthiness, so set_integrator(two_sided=1) is a
      // wrong type rather than a silent conversion.
      if (!PyBool_Check(value.ptr())) {
        throw nb::value_error((what + " must be a bool").c_str());
      }
      staged.push_back({&socket, value.ptr() == Py_True});
      return;
    case SocketType::INT:
    case SocketType::UINT: {
      const long long converted = as_integer(value, what, WrongTypeError::VALUE_ERROR);
      if (socket.type == SocketType::UINT) {
        // seed is the one uint socket. The Node stores a 32-bit unsigned value.
        if (converted < 0 ||
            static_cast<unsigned long long>(converted) > std::numeric_limits<unsigned int>::max())
        {
          throw nb::value_error((what + " is out of range").c_str());
        }
        staged.push_back({&socket, static_cast<uint>(converted)});
        return;
      }
      if (converted < std::numeric_limits<int>::min() ||
          converted > std::numeric_limits<int>::max())
      {
        throw nb::value_error((what + " is out of range").c_str());
      }
      check_integrator_precondition(name, converted);
      staged.push_back({&socket, static_cast<int>(converted)});
      return;
    }
    case SocketType::FLOAT:
      // Any real number, converted as PyFloat_AsDouble does; the socket stores its float32 value
      // (the pyi's "stores its float32 value").
      staged.push_back(
          {&socket, static_cast<float>(as_real(value, what, WrongTypeError::VALUE_ERROR))});
      return;
    case SocketType::ENUM: {
      if (!PyUnicode_Check(value.ptr())) {
        throw nb::value_error((what + " must be an enum identifier string").c_str());
      }
      const std::string identifier = nb::cast<std::string>(value);
      const NodeEnum &values = *socket.enum_values;
      if (!values.exists(ustring(identifier))) {
        throw nb::value_error((what + " has no item \"" + identifier + "\"").c_str());
      }
      staged.push_back({&socket, values[ustring(identifier)]});
      return;
    }
    case SocketType::VECTOR: {
      nb::sequence sequence;
      if (!nb::try_cast<nb::sequence>(value, sequence) || nb::len(sequence) != 3) {
        throw nb::value_error((what + " must be a (x, y, z) sequence").c_str());
      }
      const double x = as_real(sequence[0], what, WrongTypeError::VALUE_ERROR);
      const double y = as_real(sequence[1], what, WrongTypeError::VALUE_ERROR);
      const double z = as_real(sequence[2], what, WrongTypeError::VALUE_ERROR);
      staged.push_back({&socket, make_float3(float(x), float(y), float(z))});
      return;
    }
    default:
      throw nb::value_error((what + ": unsupported socket type").c_str());
  }
}

// Store one converted knob. Only called once every knob of the call has converted, so the
// integrator never holds half a call.
void apply_staged_knob(PainterlyIntegrator &integrator, const StagedKnob &knob)
{
  const SocketType &socket = *knob.socket;
  switch (socket.type) {
    case SocketType::BOOLEAN:
      integrator.set(socket, std::get<bool>(knob.value));
      return;
    case SocketType::INT:
    case SocketType::ENUM:
      // The Node stores an enum as its integer value (graph/node.h, Node::set(SocketType, int)).
      integrator.set(socket, std::get<int>(knob.value));
      return;
    case SocketType::UINT:
      integrator.set(socket, std::get<uint>(knob.value));
      return;
    case SocketType::FLOAT:
      integrator.set(socket, std::get<float>(knob.value));
      return;
    case SocketType::VECTOR:
      integrator.set(socket, std::get<float3>(knob.value));
      return;
    default:
      // Unreachable: stage_socket_from_python rejects every other socket type.
      throw std::logic_error("set_integrator: unsupported socket type " +
                             SocketType::type_name(socket.type).string());
  }
}

// The current value of a socket, converted by its type (Scene.get_integrator). A float value is
// the socket's float32, widened to a Python float.
nb::object get_socket(const PainterlyIntegrator &integrator, const SocketType &socket)
{
  switch (socket.type) {
    case SocketType::BOOLEAN:
      return nb::bool_(integrator.get_bool(socket));
    case SocketType::INT:
      return nb::int_(integrator.get_int(socket));
    case SocketType::UINT:
      return nb::int_(integrator.get_uint(socket));
    case SocketType::FLOAT:
      return nb::float_(double(integrator.get_float(socket)));
    case SocketType::ENUM:
      return nb::str(
          enum_identifier(*socket.enum_values, integrator.get_int(socket), "get_integrator")
              .c_str());
    case SocketType::VECTOR: {
      const float3 value = integrator.get_float3(socket);
      return nb::make_tuple(
          nb::float_(double(value.x)), nb::float_(double(value.y)), nb::float_(double(value.z)));
    }
    default:
      throw std::runtime_error("get_integrator: unsupported socket type for " +
                               socket.name.string());
  }
}

// ---------------------------------------------------------------------------------------------
// Array inputs and the other typed arguments of Scene. The pyi makes every dtype and shape part of
// the contract, so a wrong one raises TypeError: there is no silent conversion (nanobind's
// convert = false).
// ---------------------------------------------------------------------------------------------

template<typename T>
nb::ndarray<nb::numpy, const T, nb::c_contig> cast_array(nb::handle value, const std::string &what)
{
  nb::ndarray<nb::numpy, const T, nb::c_contig> array;
  if (!nb::try_cast<nb::ndarray<nb::numpy, const T, nb::c_contig>>(value, array, false)) {
    throw nb::type_error((what + ": expected a C-contiguous numpy array of the exact dtype " +
                          std::string(nb::detail::dtype_traits<T>::name.text))
                             .c_str());
  }
  return array;
}

// The domain and std spellings of add_mesh's attributes (_painterly.pyi, AttributeDomain and
// AttributeStd), with the element and standard they name (kernel/types.h).
PainterlyAttributeDomain attribute_domain_from_python(const std::string &name)
{
  if (name == "vertex") {
    return PainterlyAttributeDomain::Vertex;
  }
  if (name == "face") {
    return PainterlyAttributeDomain::Face;
  }
  if (name == "corner") {
    return PainterlyAttributeDomain::Corner;
  }
  throw nb::value_error(
      "Scene.add_mesh: an attribute domain is \"vertex\", \"face\" or \"corner\"");
}

int attribute_standard_from_python(const std::string &name)
{
  if (name.empty()) {
    return ATTR_STD_NONE;
  }
  if (name == "uv") {
    return ATTR_STD_UV;
  }
  if (name == "vertex_color") {
    return ATTR_STD_VERTEX_COLOR;
  }
  if (name == "uv_tangent") {
    return ATTR_STD_UV_TANGENT;
  }
  if (name == "uv_tangent_sign") {
    return ATTR_STD_UV_TANGENT_SIGN;
  }
  if (name == "pointiness") {
    return ATTR_STD_POINTINESS;
  }
  if (name == "random_per_island") {
    return ATTR_STD_RANDOM_PER_ISLAND;
  }
  throw nb::value_error(
      "Scene.add_mesh: an attribute std is \"\", \"uv\", \"vertex_color\", \"uv_tangent\", "
      "\"uv_tangent_sign\", \"pointiness\" or \"random_per_island\"");
}

// One attribute entry (name, domain, std, data) of add_mesh (MESHATTR, _painterly.pyi). The data
// is float32 (V, k), (T, k) or (T, 3, k), or uint8 (T, 3, 4) for a byte colour on the corner
// domain. A wrong dtype raises TypeError and a wrong shape or name ValueError (the pyi's rules).
PainterlyMeshAttribute mesh_attribute_from_python(nb::handle entry,
                                                  const size_t num_verts,
                                                  const size_t num_tris)
{
  nb::sequence fields;
  if (PyUnicode_Check(entry.ptr()) || !nb::try_cast<nb::sequence>(entry, fields) ||
      nb::len(fields) != 4)
  {
    throw nb::type_error("Scene.add_mesh: an attribute is (name, domain, std, data)");
  }
  nb::object name_value = fields[0];
  nb::object domain_value = fields[1];
  nb::object std_value = fields[2];
  nb::object data = fields[3];
  if (!PyUnicode_Check(name_value.ptr()) || !PyUnicode_Check(domain_value.ptr()) ||
      !PyUnicode_Check(std_value.ptr()))
  {
    throw nb::type_error("Scene.add_mesh: an attribute's name, domain and std are strings");
  }
  PainterlyMeshAttribute attribute;
  attribute.name = nb::cast<std::string>(name_value);
  attribute.domain = attribute_domain_from_python(nb::cast<std::string>(domain_value));
  attribute.standard = attribute_standard_from_python(nb::cast<std::string>(std_value));
  const std::string what = "Scene.add_mesh: attribute \"" + attribute.name + "\"";

  nb::ndarray<nb::numpy, const uint8_t, nb::c_contig> bytes;
  if (nb::try_cast<nb::ndarray<nb::numpy, const uint8_t, nb::c_contig>>(data, bytes, false)) {
    if (attribute.domain != PainterlyAttributeDomain::Corner) {
      throw nb::type_error((what + ": a uint8 (byte) array is a corner colour").c_str());
    }
    if (bytes.ndim() != 3 || bytes.shape(0) != num_tris ||
        bytes.shape(1) != PAINTERLY_TRIANGLE_CORNERS || bytes.shape(2) != 4)
    {
      throw nb::value_error((what + ": a byte colour has shape (T, 3, 4)").c_str());
    }
    attribute.is_byte = true;
    attribute.components = 4;
    attribute.bytes.assign(bytes.data(), bytes.data() + bytes.size());
    return attribute;
  }
  const auto values = cast_array<float>(data, what);
  const size_t rows = attribute.domain == PainterlyAttributeDomain::Vertex ? num_verts : num_tris;
  const bool corner = attribute.domain == PainterlyAttributeDomain::Corner;
  if (values.ndim() != (corner ? 3u : 2u) || values.shape(0) != rows ||
      (corner && values.shape(1) != PAINTERLY_TRIANGLE_CORNERS))
  {
    throw nb::value_error((what + ": the data has the wrong shape for its domain").c_str());
  }
  attribute.components = int(values.shape(values.ndim() - 1));
  if (attribute.components < 1 || attribute.components > 4) {
    throw nb::value_error((what + ": 1 to 4 components").c_str());
  }
  attribute.values.assign(values.data(), values.data() + values.size());
  return attribute;
}

// A (T,) per-triangle flag array of bool or uint8 (nonzero is set), as 0 or 1 bytes. A wrong
// dtype or rank is a TypeError, a length other than `count` a ValueError (_painterly.pyi).
std::vector<uint8_t> smooth_flags_from_python(nb::handle value,
                                              const size_t count,
                                              const std::string &what)
{
  std::vector<uint8_t> flags;
  nb::ndarray<nb::numpy, const bool, nb::c_contig> bools;
  nb::ndarray<nb::numpy, const uint8_t, nb::c_contig> bytes;
  if (nb::try_cast<nb::ndarray<nb::numpy, const bool, nb::c_contig>>(value, bools, false)) {
    if (bools.ndim() != 1) {
      throw nb::type_error((what + ": must have shape (T,)").c_str());
    }
    if (bools.shape(0) != count) {
      throw nb::value_error((what + ": needs one entry per triangle").c_str());
    }
    for (size_t t = 0; t < count; t++) {
      flags.push_back(bools.data()[t] ? 1 : 0);
    }
    return flags;
  }
  if (nb::try_cast<nb::ndarray<nb::numpy, const uint8_t, nb::c_contig>>(value, bytes, false)) {
    if (bytes.ndim() != 1) {
      throw nb::type_error((what + ": must have shape (T,)").c_str());
    }
    if (bytes.shape(0) != count) {
      throw nb::value_error((what + ": needs one entry per triangle").c_str());
    }
    for (size_t t = 0; t < count; t++) {
      flags.push_back(bytes.data()[t] != 0 ? 1 : 0);
    }
    return flags;
  }
  throw nb::type_error(
      (what + ": expected a C-contiguous numpy array of dtype bool or uint8").c_str());
}

// A (rows, cols) array of `T`, row-major and C-contiguous, as `std::vector<T>`.
template<typename T>
std::vector<T> matrix_from_python(nb::handle value,
                                  const std::string &what,
                                  const size_t rows,
                                  const size_t cols)
{
  const auto array = cast_array<T>(value, what);
  if (array.ndim() != 2 || array.shape(0) != rows || array.shape(1) != cols) {
    throw nb::type_error(
        (what + ": expected shape (" + std::to_string(rows) + ", " + std::to_string(cols) + ")")
            .c_str());
  }
  return std::vector<T>(array.data(), array.data() + rows * cols);
}

// The channels of an image array: its last axis, RGBA (the pyi's (H, W, 4)).
constexpr size_t PAINTERLY_IMAGE_CHANNELS = 4;

// The pyi's spellings of the image enums: PainterlyImageColorSpace (scene/image.h:46-77),
// ImageAlphaType (util/types_image.h:60-68), InterpolationType (:23-29) and ExtensionType
// (:79-91), lowercased and without their prefixes.
std::string image_name_from_python(nb::handle value, const char *what)
{
  if (!PyUnicode_Check(value.ptr())) {
    throw nb::type_error((std::string("Scene.add_image: ") + what + " must be a string").c_str());
  }
  return nb::cast<std::string>(value);
}

PainterlyImageColorSpace image_colorspace_from_python(const std::string &name)
{
  if (name == "scene_linear") {
    return PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR;
  }
  if (name == "scene_linear_srgb") {
    return PAINTERLY_IMAGE_COLORSPACE_SCENE_LINEAR_SRGB;
  }
  if (name == "data") {
    return PAINTERLY_IMAGE_COLORSPACE_DATA;
  }
  if (name == "converted") {
    return PAINTERLY_IMAGE_COLORSPACE_CONVERTED;
  }
  throw nb::value_error(("Scene.add_image: unknown colorspace \"" + name + "\"").c_str());
}

ImageAlphaType image_alpha_from_python(const std::string &name)
{
  if (name == "unassociated") {
    return IMAGE_ALPHA_UNASSOCIATED;
  }
  if (name == "associated") {
    return IMAGE_ALPHA_ASSOCIATED;
  }
  if (name == "channel_packed") {
    return IMAGE_ALPHA_CHANNEL_PACKED;
  }
  if (name == "ignore") {
    return IMAGE_ALPHA_IGNORE;
  }
  if (name == "auto") {
    return IMAGE_ALPHA_AUTO;
  }
  throw nb::value_error(("Scene.add_image: unknown alpha_type \"" + name + "\"").c_str());
}

InterpolationType image_interpolation_from_python(const std::string &name)
{
  if (name == "linear") {
    return INTERPOLATION_LINEAR;
  }
  if (name == "closest") {
    return INTERPOLATION_CLOSEST;
  }
  if (name == "cubic") {
    return INTERPOLATION_CUBIC;
  }
  if (name == "smart") {
    return INTERPOLATION_SMART;
  }
  throw nb::value_error(("Scene.add_image: unknown interpolation \"" + name + "\"").c_str());
}

ExtensionType image_extension_from_python(const std::string &name)
{
  if (name == "repeat") {
    return EXTENSION_REPEAT;
  }
  if (name == "extend") {
    return EXTENSION_EXTEND;
  }
  if (name == "clip") {
    return EXTENSION_CLIP;
  }
  if (name == "mirror") {
    return EXTENSION_MIRROR;
  }
  throw nb::value_error(("Scene.add_image: unknown extension \"" + name + "\"").c_str());
}

// Scene.set_colour_rows' matrices: a C-contiguous float32 (3, 3) array, row-major. A wrong dtype
// or rank is a TypeError (the pyi's contract, as above); a wrong shape is a ValueError.
std::vector<float> colour_matrix_from_python(nb::handle value, const std::string &what)
{
  const auto array = cast_array<float>(value, what);
  if (array.ndim() != 2) {
    throw nb::type_error((what + ": expected a 2-D float32 array").c_str());
  }
  if (array.shape(0) != 3 || array.shape(1) != 3) {
    throw std::invalid_argument(what + ": expected shape (3, 3)");
  }
  return std::vector<float>(array.data(), array.data() + 9);
}

// Scene.add_image's pixels: a C-contiguous (H, W, 4) array, uint8 for a byte image or float32 for
// a float image (row 0 first, scene/image.h:95-98). The dtype only picks the helper that stores
// the pixels (set_image_bytes or set_image_floats, painterly/scene): the source type and the alpha
// association are decided there.
struct ImagePixelsArray {
  nb::ndarray<nb::numpy, const uint8_t, nb::c_contig> bytes;
  nb::ndarray<nb::numpy, const float, nb::c_contig> floats;
  bool is_byte = false;
  size_t width = 0;
  size_t height = 0;
};

ImagePixelsArray image_pixels_from_python(nb::handle value)
{
  const char *message =
      "Scene.add_image: pixels must be a C-contiguous uint8 or float32 array of shape (H, W, 4)";
  ImagePixelsArray array;
  if (nb::try_cast<nb::ndarray<nb::numpy, const uint8_t, nb::c_contig>>(value, array.bytes, false))
  {
    if (array.bytes.ndim() != 3 || array.bytes.shape(2) != PAINTERLY_IMAGE_CHANNELS) {
      throw nb::type_error(message);
    }
    array.is_byte = true;
    array.width = array.bytes.shape(1);
    array.height = array.bytes.shape(0);
  }
  else if (nb::try_cast<nb::ndarray<nb::numpy, const float, nb::c_contig>>(
               value, array.floats, false))
  {
    if (array.floats.ndim() != 3 || array.floats.shape(2) != PAINTERLY_IMAGE_CHANNELS) {
      throw nb::type_error(message);
    }
    array.width = array.floats.shape(1);
    array.height = array.floats.shape(0);
  }
  else {
    throw nb::type_error(message);
  }
  return array;
}

// Scene.add_image's converted: the (H, W, 4) float32 pixels in scene linear, of the same H and W
// as the pixels.
nb::ndarray<nb::numpy, const float, nb::c_contig> converted_from_python(
    nb::handle value, const ImagePixelsArray &pixels)
{
  nb::ndarray<nb::numpy, const float, nb::c_contig> array;
  if (!nb::try_cast<nb::ndarray<nb::numpy, const float, nb::c_contig>>(value, array, false)) {
    throw nb::type_error(
        "Scene.add_image: converted must be a C-contiguous float32 array of shape (H, W, 4)");
  }
  if (array.ndim() != 3 || array.shape(0) != pixels.height || array.shape(1) != pixels.width ||
      array.shape(2) != PAINTERLY_IMAGE_CHANNELS)
  {
    throw nb::type_error("Scene.add_image: converted must have the shape (H, W, 4) of pixels");
  }
  return array;
}

// The pyi's LobeKind spellings of PainterlyLobeKind (painterly/kernel/types.h, SPEC §6).
int lobe_kind_from_python(nb::handle value)
{
  if (!PyUnicode_Check(value.ptr())) {
    throw nb::type_error("Scene.add_material: a lobe kind must be a string");
  }
  const std::string kind = nb::cast<std::string>(value);
  if (kind == "diffuse") {
    return LOBE_DIFFUSE;
  }
  if (kind == "mirror") {
    return LOBE_MIRROR;
  }
  if (kind == "glass") {
    return LOBE_GLASS;
  }
  if (kind == "transparent") {
    return LOBE_TRANSPARENT;
  }
  throw nb::value_error(("Scene.add_material: unknown lobe kind \"" + kind + "\"").c_str());
}

// The pyi's "ghost" / "exact" (PainterlySphereIntersection, SPEC §5, §9).
int sphere_intersection_from_python(nb::handle value)
{
  if (!PyUnicode_Check(value.ptr())) {
    throw nb::type_error("Scene.add_sphere: intersection must be \"ghost\" or \"exact\"");
  }
  const std::string intersection = nb::cast<std::string>(value);
  if (intersection == "ghost") {
    return SPHERE_GHOST;
  }
  if (intersection == "exact") {
    return SPHERE_EXACT;
  }
  throw nb::value_error(
      ("Scene.add_sphere: unknown intersection \"" + intersection + "\"").c_str());
}

// The pyi's "horizontal" / "vertical" (PainterlyCameraFit, SPEC §7).
PainterlyCameraFit camera_fit_from_python(nb::handle value)
{
  if (!PyUnicode_Check(value.ptr())) {
    throw nb::type_error("Scene: fit must be \"horizontal\" or \"vertical\"");
  }
  const std::string fit = nb::cast<std::string>(value);
  if (fit == "horizontal") {
    return PainterlyCameraFit::FIT_HORIZONTAL;
  }
  if (fit == "vertical") {
    return PainterlyCameraFit::FIT_VERTICAL;
  }
  throw nb::value_error(("Scene: unknown fit \"" + fit + "\"").c_str());
}

// A Python integer that must fit in a C int (a signed 32-bit value): a ValueError otherwise.
int int_from_python(nb::handle value, const std::string &what)
{
  const long long converted = as_integer(value, what);
  if (converted < std::numeric_limits<int>::min() || converted > std::numeric_limits<int>::max()) {
    throw nb::value_error((what + " must fit in 32 bits").c_str());
  }
  return int(converted);
}

// The camera clip (clip_start, clip_end) of SPEC §7 (R8): a pair of reals with 0 <= clip_start <
// clip_end, else ValueError. NaN fails both comparisons and is refused too.
std::pair<double, double> camera_clip_from_python(nb::handle value, const std::string &what)
{
  nb::sequence sequence;
  if (!nb::try_cast<nb::sequence>(value, sequence) || nb::len(sequence) != 2) {
    throw nb::type_error((what + ": clip must be a (clip_start, clip_end) pair").c_str());
  }
  const double clip_start = as_real(sequence[0], what);
  const double clip_end = as_real(sequence[1], what);
  if (!(0.0 <= clip_start && clip_start < clip_end)) {
    throw nb::value_error((what + ": clip must satisfy 0 <= clip_start < clip_end").c_str());
  }
  return {clip_start, clip_end};
}

// A (x, y, z) sequence of real numbers as a double3, converted as PyFloat_AsDouble does.
double3 double3_from_python(nb::handle value, const std::string &what)
{
  nb::sequence sequence;
  if (!nb::try_cast<nb::sequence>(value, sequence) || nb::len(sequence) != 3) {
    throw nb::type_error((what + ": expected a (x, y, z) sequence").c_str());
  }
  const double x = as_real(sequence[0], what);
  const double y = as_real(sequence[1], what);
  const double z = as_real(sequence[2], what);
  return make_double3(x, y, z);
}

// A (x, y, z) sequence of reals as a float3 socket value, converted as double3_from_python does.
float3 float3_socket_from_python(nb::handle value, const std::string &what)
{
  const double3 converted = double3_from_python(value, what);
  return make_float3(float(converted.x), float(converted.y), float(converted.z));
}

// ---------------------------------------------------------------------------------------------
// Shader graphs (Scene.add_shader, card M6b B6). A node is (Cycles type name, parameters by member
// name, linkable input defaults by UI name); a link is (from node, output UI name, to node, input
// UI name). Socket names follow T6.4's rule (docs/tasks/M6b/B2 and BRIEF.md:52-55).
// ---------------------------------------------------------------------------------------------

// Scene.add_ies's text (V1X-NODES batch 29): the raw bytes of an IES file, which Cycles reads and
// hashes as bytes (path_read_text, light.cpp:1533-1548). A str is refused: it would be encoded
// here.
std::string ies_bytes_from_python(nb::handle value)
{
  if (!nb::isinstance<nb::bytes>(value)) {
    throw nb::type_error("Scene.add_ies: text must be bytes");
  }
  const nb::bytes text = nb::cast<nb::bytes>(value);
  return std::string(text.c_str(), text.size());
}

// The tuple shapes of the pyi's add_shader (src/blender/_painterly.pyi, class Scene).
constexpr size_t kNodeTupleSize = 3;
constexpr size_t kLinkTupleSize = 4;
// The pyi's to-node -1: the graph's output node (scene/shader_graph.cpp:243-246).
constexpr long long kOutputNodeIndex = -1;

// The reserved parameter name of an image node (M6b N10): an int, a Scene.add_image index, which
// sets the node's ImageHandle. It is not a socket, so it is checked before the socket lookup, and
// it is an unknown parameter on every node that is not an image slot (ImageTextureNode and
// EnvironmentTextureNode, special_type SHADER_SPECIAL_TYPE_IMAGE_SLOT).
constexpr const char *kImageParameter = "image";

// The reserved parameter name of an IES light node (V1X-NODES batch 29; binding revision 3): an
// int, a Scene.add_ies slot, which sets the node's profile. Like `image` it is not a socket, so it
// is read before the socket lookup, and it is an unknown parameter on every other node (the lookup
// refuses it there). The node's type name is the Cycles type of ShaderNodeTexIES (node_table.py).
constexpr const char *kIesSlotParameter = "ies_slot";
constexpr const char *kIesLightType = "ies_light";

// util/transform.h:52-65: a Transform is three float4 rows, so make_transform takes twelve floats.
constexpr size_t kTransformRows = 3;
constexpr size_t kTransformCols = 4;
// A 4x4 has one more row, the affine's (0, 0, 0, 1), which is validated and ignored.
constexpr size_t kTransformRowsWithAffineRow = kTransformRows + 1;

// A row-major sequence of three or four rows of four reals as a Transform (Texture Coordinate's
// ob_tfm is the only one the vendored definitions use). make_transform takes the twelve floats of
// the first three rows; the fourth row of a 4x4 is validated and ignored, as Transform has none.
Transform transform_socket_from_python(nb::handle value, const std::string &what)
{
  nb::sequence rows;
  if (!nb::try_cast<nb::sequence>(value, rows) ||
      (nb::len(rows) != kTransformRows && nb::len(rows) != kTransformRowsWithAffineRow))
  {
    throw nb::type_error((what + ": expected three or four rows of four reals").c_str());
  }
  std::array<float, kTransformRows * kTransformCols> cells{};
  for (size_t row = 0; row < nb::len(rows); row++) {
    nb::sequence values;
    if (!nb::try_cast<nb::sequence>(rows[row], values) || nb::len(values) != kTransformCols) {
      throw nb::type_error((what + ": expected rows of four reals").c_str());
    }
    for (size_t col = 0; col < kTransformCols; col++) {
      const float converted = float(as_real(values[col], what));
      if (row < kTransformRows) {
        cells[kTransformCols * row + col] = converted;
      }
    }
  }
  return make_transform(cells[0],
                        cells[1],
                        cells[2],
                        cells[3],
                        cells[4],
                        cells[5],
                        cells[6],
                        cells[7],
                        cells[8],
                        cells[9],
                        cells[10],
                        cells[11]);
}

// The value of one array parameter (N5, card "## Interface"; the three array types of Cycles' node
// definitions, RGBRampNode.inc:5-6, RGBCurvesNode.inc:5 and VectorCurvesNode.inc:5): a sequence of
// reals for FLOAT_ARRAY, a sequence of (r, g, b) sequences for COLOR_ARRAY and VECTOR_ARRAY (both
// are array<packed_float3>, graph/node_type.h). A str is a sequence too and is refused. Each
// element converts as the scalar and COLOR cases convert one. Any other shape is a TypeError.
void set_array_parameter_from_python(ShaderNode &node,
                                     const SocketType &socket,
                                     nb::handle value,
                                     const std::string &what)
{
  nb::sequence elements;
  if (PyUnicode_Check(value.ptr()) || !nb::try_cast<nb::sequence>(value, elements)) {
    throw nb::type_error((what + " must be a sequence").c_str());
  }
  const size_t count = nb::len(elements);
  if (socket.type == SocketType::FLOAT_ARRAY) {
    array<float> values(count);
    for (size_t index = 0; index < count; index++) {
      values[index] = float(as_real(elements[index], what));
    }
    node.set(socket, values);
    return;
  }
  // COLOR_ARRAY and VECTOR_ARRAY: the caller's dispatch admits no other array type.
  array<packed_float3> values(count);
  for (size_t index = 0; index < count; index++) {
    nb::sequence channels;
    if (PyUnicode_Check(elements[index].ptr()) ||
        !nb::try_cast<nb::sequence>(elements[index], channels) || nb::len(channels) != 3)
    {
      throw nb::type_error((what + " must be a sequence of (r, g, b) sequences").c_str());
    }
    const double x = as_real(channels[0], what);
    const double y = as_real(channels[1], what);
    const double z = as_real(channels[2], what);
    values[index] = make_float3(float(x), float(y), float(z));
  }
  node.set(socket, values);
}

// The value of one node parameter (BRIEF.md:52-55: a parameter is a socket without a ShaderInput,
// set by member name, an enum by its NodeEnum name). The nine socket types are the ones the
// committed node definitions use, plus the two array types of N5; anything else is a socket this
// API has no Python form for.
void set_parameter_from_python(ShaderNode &node,
                               const SocketType &socket,
                               nb::handle value,
                               const std::string &what)
{
  switch (socket.type) {
    case SocketType::BOOLEAN:
      // bool only: nb::cast<bool> would raise std::bad_cast, which nanobind reports as
      // RuntimeError.
      if (!PyBool_Check(value.ptr())) {
        throw nb::type_error((what + " must be a bool").c_str());
      }
      node.set(socket, value.ptr() == Py_True);
      return;
    case SocketType::INT:
      node.set(socket, int(as_integer(value, what)));
      return;
    case SocketType::FLOAT:
      node.set(socket, float(as_real(value, what)));
      return;
    case SocketType::COLOR:
    case SocketType::VECTOR:
    case SocketType::POINT:
    case SocketType::NORMAL:
      node.set(socket, float3_socket_from_python(value, what));
      return;
    case SocketType::STRING:
      if (!PyUnicode_Check(value.ptr())) {
        throw nb::type_error((what + " must be a string").c_str());
      }
      node.set(socket, ustring(nb::cast<std::string>(value)));
      return;
    case SocketType::ENUM: {
      if (!PyUnicode_Check(value.ptr())) {
        throw nb::type_error((what + " must be an enum name string").c_str());
      }
      const std::string name = nb::cast<std::string>(value);
      // Node::set(SocketType, ustring) asserts on an unknown name and sets nothing in a release
      // build (graph/node.cpp:105-113), so the name is checked before the set.
      if (!socket.enum_values->exists(ustring(name))) {
        throw nb::value_error((what + " has no enum item \"" + name + "\"").c_str());
      }
      node.set(socket, ustring(name));
      return;
    }
    case SocketType::TRANSFORM:
      node.set(socket, transform_socket_from_python(value, what));
      return;
    case SocketType::FLOAT_ARRAY:
    case SocketType::COLOR_ARRAY:
    case SocketType::VECTOR_ARRAY:
      set_array_parameter_from_python(node, socket, value, what);
      return;
    default:
      throw nb::value_error((what + ": socket type " +
                             SocketType::type_name(socket.type).string() + " has no Python form")
                                .c_str());
  }
}

// The value of one unlinked linkable input, by UI name (BRIEF.md:54). A closure input has no value
// form: it is supplied by a link only (SOCKET_IN_CLOSURE registers default_value = nullptr).
void set_linkable_input_from_python(ShaderNode &node,
                                    const std::string &ui_name,
                                    nb::handle value,
                                    const std::string &what)
{
  ShaderInput *input = node.input(ustring(ui_name));
  if (input == nullptr) {
    throw nb::value_error((what + ": node has no linkable input \"" + ui_name + "\"").c_str());
  }
  const SocketType &socket = input->socket_type;
  const std::string label = what + " input \"" + ui_name + "\"";
  switch (socket.type) {
    case SocketType::CLOSURE:
      throw nb::value_error((label + " is a closure, which comes from a link only").c_str());
    case SocketType::BOOLEAN:
    case SocketType::INT:
    case SocketType::FLOAT:
    case SocketType::COLOR:
    case SocketType::VECTOR:
    case SocketType::POINT:
    case SocketType::NORMAL:
      set_parameter_from_python(node, socket, value, label);
      return;
    default:
      throw nb::value_error((label + ": socket type " +
                             SocketType::type_name(socket.type).string() + " has no Python form")
                                .c_str());
  }
}

// The graph of one Scene.add_shader call. Every node, parameter, default, link and index is
// checked here, before the caller's scene sees the graph, so a rejected call adds no shader.
std::unique_ptr<ShaderGraph> shader_graph_from_python(const PainterlyScene &scene,
                                                      nb::handle nodes,
                                                      nb::handle links)
{
  nb::sequence node_list;
  if (!nb::try_cast<nb::sequence>(nodes, node_list)) {
    throw nb::type_error("Scene.add_shader: nodes must be a list of nodes");
  }
  nb::sequence link_list;
  if (!nb::try_cast<nb::sequence>(links, link_list)) {
    throw nb::type_error("Scene.add_shader: links must be a list of links");
  }

  unique_ptr<ShaderGraph> graph = make_unique<ShaderGraph>();
  std::vector<ShaderNode *> created;
  for (size_t i = 0; i < nb::len(node_list); i++) {
    const std::string what = "Scene.add_shader: node " + std::to_string(i);
    nb::sequence entry;
    if (!nb::try_cast<nb::sequence>(node_list[i], entry) || nb::len(entry) != kNodeTupleSize) {
      throw nb::type_error((what + " is (type name, parameters, defaults)").c_str());
    }
    if (!PyUnicode_Check(entry[0].ptr())) {
      throw nb::type_error((what + ": the type name must be a string").c_str());
    }
    const std::string type_name = nb::cast<std::string>(entry[0]);
    const NodeType *type = NodeType::find(ustring(type_name));
    if (type == nullptr) {
      throw nb::value_error(("Scene.add_shader: unknown node type \"" + type_name + "\"").c_str());
    }
    if (!PyDict_Check(entry[1].ptr()) || !PyDict_Check(entry[2].ptr())) {
      throw nb::type_error((what + ": parameters and defaults must be dicts").c_str());
    }
    ShaderNode *node = graph->create_node(type);
    created.push_back(node);

    // Parameters: found by member name. A linkable input is not a parameter (it has a ShaderInput
    // and belongs in the defaults).
    const nb::dict parameters = nb::borrow<nb::dict>(entry[1]);
    for (const auto [key_handle, value] : parameters) {
      if (!PyUnicode_Check(key_handle.ptr())) {
        throw nb::type_error((what + ": parameter names must be strings").c_str());
      }
      const std::string key = nb::cast<std::string>(key_handle);
      if (key == kImageParameter && node->special_type == SHADER_SPECIAL_TYPE_IMAGE_SLOT) {
        // The index is checked by PainterlyScene::image_handle, which throws std::invalid_argument
        // (a ValueError) for an index that add_image did not return.
        const long long index = as_integer(value, what + " parameter \"image\"");
        if (index < 0 || index > std::numeric_limits<int>::max()) {
          throw nb::value_error((what + " parameter \"image\" is not an image index").c_str());
        }
        set_image_slot_handle(*node, scene.image_handle(int(index)));
        continue;
      }
      if (key == kIesSlotParameter && type_name == kIesLightType) {
        // The slot is checked by PainterlyScene::ies_is_valid, which throws std::invalid_argument
        // (a ValueError) for a slot that add_ies did not return.
        const long long slot = as_integer(value, what + " parameter \"ies_slot\"");
        if (slot < 0 || slot > std::numeric_limits<int>::max()) {
          throw nb::value_error((what + " parameter \"ies_slot\" is not an IES slot").c_str());
        }
        scene.ies_is_valid(int(slot));
        set_ies_light_slot(*node, int(slot));
        continue;
      }
      const SocketType *socket = type->find_input(ustring(key));
      if (socket == nullptr) {
        throw nb::value_error(
            (what + ": node type " + type_name + " has no parameter \"" + key + "\"").c_str());
      }
      if (socket->flags & SocketType::LINKABLE) {
        throw nb::value_error(
            (what + ": \"" + key + "\" is a linkable input, so it belongs in the defaults")
                .c_str());
      }
      set_parameter_from_python(*node, *socket, value, what + " parameter \"" + key + "\"");
    }

    // Defaults of the unlinked linkable inputs, found by UI name.
    const nb::dict defaults = nb::borrow<nb::dict>(entry[2]);
    for (const auto [key_handle, value] : defaults) {
      if (!PyUnicode_Check(key_handle.ptr())) {
        throw nb::type_error((what + ": input names must be strings").c_str());
      }
      set_linkable_input_from_python(*node, nb::cast<std::string>(key_handle), value, what);
    }
  }

  for (size_t i = 0; i < nb::len(link_list); i++) {
    const std::string what = "Scene.add_shader: link " + std::to_string(i);
    nb::sequence entry;
    if (!nb::try_cast<nb::sequence>(link_list[i], entry) || nb::len(entry) != kLinkTupleSize) {
      throw nb::type_error((what + " is (from node, output, to node, input)").c_str());
    }
    if (!PyUnicode_Check(entry[1].ptr()) || !PyUnicode_Check(entry[3].ptr())) {
      throw nb::type_error((what + ": socket names must be strings").c_str());
    }
    const long long from_index = as_integer(entry[0], what + ": from node");
    const long long to_index = as_integer(entry[2], what + ": to node");
    const std::string output_name = nb::cast<std::string>(entry[1]);
    const std::string input_name = nb::cast<std::string>(entry[3]);
    if (from_index < 0 || size_t(from_index) >= created.size()) {
      throw nb::value_error(
          (what + ": from node " + std::to_string(from_index) + " is out of range").c_str());
    }
    ShaderNode *to_node = nullptr;
    if (to_index == kOutputNodeIndex) {
      /* The output node is nodes[0], as ShaderGraph::output() casts it (shader_graph.cpp:243-246).
       * The cast is not written here: OutputNode is incomplete in this translation unit. */
      to_node = graph->nodes[0];
    }
    else if (to_index >= 0 && size_t(to_index) < created.size()) {
      to_node = created[size_t(to_index)];
    }
    else {
      throw nb::value_error(
          (what + ": to node " + std::to_string(to_index) + " is out of range").c_str());
    }
    ShaderNode *from_node = created[size_t(from_index)];
    ShaderOutput *output = from_node->output(ustring(output_name));
    if (output == nullptr) {
      throw nb::value_error((what + ": node " + std::to_string(from_index) + " has no output \"" +
                             output_name + "\"")
                                .c_str());
    }
    ShaderInput *input = to_node->input(ustring(input_name));
    if (input == nullptr) {
      throw nb::value_error(
          (what + ": node " + std::to_string(to_index) + " has no input \"" + input_name + "\"")
              .c_str());
    }
    graph->connect(output, input);
  }
  return graph;
}

// The (3, 4) or (4, 4) row-major object_to_world of the pyi, as the 3x4 affine the core stores. A
// 4x4's last row is the affine's (0, 0, 0, 1), so its first three rows are the 3x4.
std::array<float, 12> object_to_world_from_python(nb::handle value, const std::string &what)
{
  const auto array = cast_array<float>(value, what);
  if (array.ndim() != 2) {
    throw nb::type_error((what + ": expected a 2-dimensional array").c_str());
  }
  const size_t rows = array.shape(0);
  const size_t cols = array.shape(1);
  if (!((rows == 3 && cols == 4) || (rows == 4 && cols == 4))) {
    throw nb::type_error((what + ": expected shape (3, 4) or (4, 4)").c_str());
  }
  std::array<float, 12> transform{};
  for (size_t row = 0; row < 3; row++) {
    for (size_t col = 0; col < 4; col++) {
      transform[4 * row + col] = array.data()[cols * row + col];
    }
  }
  return transform;
}

// The stubs of the wave-4 cards (OBJINFO, VIEWPORT-EDITS, COLOUR-ROWS) raise NotImplementedError,
// which nanobind has no builtin for, so the Python error is set here and rethrown.
[[noreturn]] void raise_not_implemented(const char *what)
{
  PyErr_SetString(PyExc_NotImplementedError,
                  (std::string(what) + " is not implemented yet").c_str());
  throw nb::python_error();
}

// A (4, 4) or (3, 4) row-major float64 matrix as a 3x4 affine (camera_to_world of the pyi).
std::array<double, 12> affine_3x4_from_python(nb::handle value, const std::string &what)
{
  const auto array = cast_array<double>(value, what);
  if (array.ndim() != 2) {
    throw nb::type_error((what + ": expected a 2-dimensional array").c_str());
  }
  const size_t rows = array.shape(0);
  const size_t cols = array.shape(1);
  if (!((rows == 3 && cols == 4) || (rows == 4 && cols == 4))) {
    throw nb::type_error((what + ": expected shape (3, 4) or (4, 4)").c_str());
  }
  std::array<double, 12> transform{};
  for (size_t row = 0; row < 3; row++) {
    for (size_t col = 0; col < 4; col++) {
      transform[4 * row + col] = array.data()[cols * row + col];
    }
  }
  return transform;
}

// The session's report as the pyi's progress() dict (D13's state strings).
const char *session_state_name(const PainterlySessionState state)
{
  switch (state) {
    case PainterlySessionState::STATE_IDLE:
      return "idle";
    case PainterlySessionState::STATE_RENDERING:
      return "rendering";
    case PainterlySessionState::STATE_DONE:
      return "done";
    case PainterlySessionState::STATE_CANCELLED:
      return "cancelled";
    case PainterlySessionState::STATE_ERROR:
      return "error";
  }
  throw std::runtime_error("progress: unknown session state");
}

// A fresh numpy array that owns a copy of `values` (combined(), k_consumed(), object_id()). The
// caller can never see a later batch through it (T3.15).
template<typename T>
nb::ndarray<nb::numpy, T> numpy_copy(const std::vector<T> &values,
                                     const std::vector<size_t> &shape)
{
  auto *heap = new std::vector<T>(values);
  if (heap->empty()) {
    // numpy wants a non-null data pointer even for a zero-size array; the shape stays as given.
    heap->resize(1);
  }
  nb::capsule owner(heap,
                    [](void *pointer) noexcept { delete static_cast<std::vector<T> *>(pointer); });
  return nb::ndarray<nb::numpy, T>(heap->data(), shape.size(), shape.data(), owner);
}

// The pyi's DataPass names, their PainterlyDataPass flags (integrator/buffers.h) and channel
// counts.
struct DataPassName {
  const char *name;
  PainterlyDataPass flag;
  size_t channels;
};

constexpr std::array<DataPassName, 6> DATA_PASS_NAMES = {{
    {"depth", DATA_PASS_DEPTH, 1},
    {"position", DATA_PASS_POSITION, 3},
    {"normal", DATA_PASS_NORMAL, 3},
    {"diffuse_color", DATA_PASS_DIFFUSE_COLOR, 3},
    {"emission", DATA_PASS_EMISSION, 3},
    {"material_index", DATA_PASS_MATERIAL_INDEX, 1},
}};

// The entry of DATA_PASS_NAMES called `name`; ValueError for any other name (pyi: Session.start).
const DataPassName &data_pass_by_name(const std::string &name)
{
  for (const DataPassName &entry : DATA_PASS_NAMES) {
    if (name == entry.name) {
      return entry;
    }
  }
  throw nb::value_error(("unknown data pass '" + name + "'").c_str());
}

// The numpy copy of one data pass of `buffers`: (H, W) or (H, W, 3) as the pyi states.
nb::object data_pass_array(const PainterlyRenderBuffers &buffers, const DataPassName &entry)
{
  if ((buffers.data_passes & entry.flag) == 0) {
    throw nb::value_error(
        (std::string("data pass '") + entry.name + "' was not requested in start()").c_str());
  }
  std::vector<size_t> shape = {size_t(buffers.height), size_t(buffers.width)};
  if (entry.channels > 1) {
    shape.push_back(entry.channels);
  }
  switch (entry.flag) {
    case DATA_PASS_DEPTH:
      return nb::cast(numpy_copy<float>(buffers.depth, shape));
    case DATA_PASS_POSITION:
      return nb::cast(numpy_copy<float>(buffers.position, shape));
    case DATA_PASS_NORMAL:
      return nb::cast(numpy_copy<float>(buffers.normal, shape));
    case DATA_PASS_DIFFUSE_COLOR:
      return nb::cast(numpy_copy<float>(buffers.diffuse_color, shape));
    case DATA_PASS_EMISSION:
      return nb::cast(numpy_copy<float>(buffers.emission, shape));
    case DATA_PASS_MATERIAL_INDEX:
      return nb::cast(numpy_copy<int32_t>(buffers.material_index, shape));
    default:
      break;
  }
  throw nb::value_error((std::string("unknown data pass '") + entry.name + "'").c_str());
}

// ---------------------------------------------------------------------------------------------
// The module
// ---------------------------------------------------------------------------------------------

void bind_module(nb::module_ &m)
{
  /* Cycles' shader node registry (TQ.4 F11): built once, on the importing thread, before any
   * NodeType::find. The vendored getter reads its cache outside its lock
   * (graph/node_type.h:166-175), so a concurrent first call is a race; this call is the one that
   * fills it. */
  static std::once_flag cycles_shader_node_types_once;
  std::call_once(cycles_shader_node_types_once, [] { painterly_cycles_shader_node_types(); });

  m.doc() = "Native core of the Painterly render engine (mirrors Cycles' _cycles).";
  m.def("version_info", &version_info, "Return version and build information as a dict.");
  m.def("selftest",
        &selftest,
        "Trace one triangle through painterly_bvh. Return a dict with embree_version, "
        "tasking_system, hit, t and prim_id.");
  m.def("integrator_sockets",
        &integrator_sockets,
        "Reflection of PainterlyIntegrator (SPEC §8): one dict per socket, in socket order.");

  nb::class_<PainterlyScene>(m, "Scene")
      .def(nb::init<>())
      .def("clear", [](PainterlyScene &self) { self.clear(); })
      /* V1X-NODES batch 32: the scene's time for Scene Time (Scene.set_time, _painterly.pyi). A
       * non-finite value raises ValueError (std::invalid_argument, nanobind's translation). */
      .def(
          "set_time",
          [](PainterlyScene &self, double seconds, double frame) {
            self.set_time(seconds, frame);
          },
          nb::arg("seconds"),
          nb::arg("frame"))
      .def(
          "add_material",
          [](PainterlyScene &self, nb::object lobes, nb::object emission) {
            nb::sequence lobe_list;
            if (!nb::try_cast<nb::sequence>(lobes, lobe_list)) {
              throw nb::type_error("Scene.add_material: lobes must be a list of lobes");
            }
            std::vector<KernelPainterlyLobe> converted;
            for (size_t i = 0; i < nb::len(lobe_list); i++) {
              nb::sequence lobe;
              if (!nb::try_cast<nb::sequence>(lobe_list[i], lobe) || nb::len(lobe) != 3) {
                throw nb::type_error("Scene.add_material: a lobe is (kind, (r, g, b), ior)");
              }
              KernelPainterlyLobe kernel_lobe{};
              kernel_lobe.kind = lobe_kind_from_python(lobe[0]);
              kernel_lobe.weight = double3_from_python(lobe[1], "add_material");
              kernel_lobe.ior = as_real(lobe[2], "Scene.add_material: ior");
              converted.push_back(kernel_lobe);
            }
            return self.add_material(converted,
                                     double3_from_python(emission, "add_material: emission"));
          },
          nb::arg("lobes"),
          nb::arg("emission") = nb::make_tuple(0.0, 0.0, 0.0))
      .def(
          "add_shader",
          [](PainterlyScene &self, nb::object nodes, nb::object links, nb::object pass_index) {
            /* The pass index is checked before the graph, so a rejected call adds no shader. It
             * is signed, as Blender's Material.pass_index is (R10). */
            const int pass = int_from_python(pass_index, "Scene.add_shader: pass_index");
            /* The whole graph is built and validated before the scene sees it, so a rejected call
             * adds no shader (BRIEF.md:204-205, and the dense indices of pyi:7). */
            return self.add_shader(shader_graph_from_python(self, nodes, links), pass);
          },
          nb::arg("nodes"),
          nb::arg("links"),
          nb::arg("pass_index") = 0)
      .def(
          "add_node_material",
          [](PainterlyScene &self, const int shader) { return self.add_node_material(shader); },
          nb::arg("shader"))
      .def(
          "add_sphere",
          [](PainterlyScene &self,
             nb::object center,
             nb::object radius,
             const int material,
             nb::object intersection,
             const int object_id,
             nb::object spot) {
            KernelPainterlySpotProfile profile{0, make_double3(0.0), 1.0, 0.0};
            if (!spot.is_none()) {
              nb::sequence fields;
              if (!nb::try_cast<nb::sequence>(spot, fields) || nb::len(fields) != 3) {
                throw nb::type_error(
                    "Scene.add_sphere: spot must be (axis, cos_half_angle, blend) or None");
              }
              nb::sequence axis;
              if (!nb::try_cast<nb::sequence>(fields[0], axis) || nb::len(axis) != 3) {
                throw nb::type_error("Scene.add_sphere: the spot axis must be (x, y, z)");
              }
              profile.enabled = 1;
              profile.direction = double3_from_python(fields[0], "add_sphere: spot axis");
              profile.cos_half_angle = as_real(fields[1], "Scene.add_sphere: cos_half_angle");
              profile.blend = as_real(fields[2], "Scene.add_sphere: blend");
            }
            return self.add_sphere(double3_from_python(center, "add_sphere: center"),
                                   as_real(radius, "Scene.add_sphere: radius"),
                                   material,
                                   static_cast<PainterlySphereIntersection>(
                                       sphere_intersection_from_python(intersection)),
                                   object_id,
                                   spot.is_none() ? nullptr : &profile);
          },
          nb::arg("center"),
          nb::arg("radius"),
          nb::arg("material"),
          nb::arg("intersection") = "ghost",
          nb::arg("object_id") = -1,
          nb::arg("spot") = nb::none())
      .def(
          "add_plane",
          [](PainterlyScene &self,
             nb::object normal,
             nb::object d,
             const int material,
             const int object_id) {
            return self.add_plane(double3_from_python(normal, "add_plane: normal"),
                                  as_real(d, "Scene.add_plane: d"),
                                  material,
                                  object_id);
          },
          nb::arg("normal"),
          nb::arg("d"),
          nb::arg("material"),
          nb::arg("object_id") = -1)
      .def(
          "add_mesh",
          [](PainterlyScene &self,
             nb::object vertices,
             nb::object triangles,
             nb::object tri_material,
             nb::object corner_normals,
             nb::object corner_uvs,
             nb::object generated,
             nb::object attributes,
             nb::object tri_smooth) {
            // The entries are parsed once the counts are known, below (MESHATTR).
            const auto vertex_array = cast_array<float>(vertices, "Scene.add_mesh: vertices");
            if (vertex_array.ndim() != 2 || vertex_array.shape(1) != PAINTERLY_POINT_FLOATS) {
              throw nb::type_error("Scene.add_mesh: vertices must have shape (V, 3)");
            }
            const auto triangle_array = cast_array<uint32_t>(triangles,
                                                             "Scene.add_mesh: triangles");
            if (triangle_array.ndim() != 2 ||
                triangle_array.shape(1) != PAINTERLY_TRIANGLE_CORNERS) {
              throw nb::type_error("Scene.add_mesh: triangles must have shape (T, 3)");
            }
            const auto material_array = cast_array<int32_t>(tri_material,
                                                            "Scene.add_mesh: tri_material");
            if (material_array.ndim() != 1 || material_array.shape(0) != triangle_array.shape(0)) {
              throw nb::type_error("Scene.add_mesh: tri_material must have shape (T,)");
            }
            std::vector<float> corner_normal_values;
            if (!corner_normals.is_none()) {
              const auto normal_array = cast_array<float>(corner_normals,
                                                          "Scene.add_mesh: corner_normals");
              if (normal_array.ndim() != 3 || normal_array.shape(0) != triangle_array.shape(0) ||
                  normal_array.shape(1) != PAINTERLY_TRIANGLE_CORNERS ||
                  normal_array.shape(2) != PAINTERLY_POINT_FLOATS)
              {
                throw nb::type_error("Scene.add_mesh: corner_normals must have shape (T, 3, 3)");
              }
              corner_normal_values.assign(normal_array.data(),
                                          normal_array.data() + normal_array.size());
            }
            // tri_smooth: the per-triangle smooth flag (SMOOTHFLAG). Nonzero is smooth; a flag
            // needs corner normals, as nothing else is shaded per triangle.
            std::vector<uint8_t> smooth_values;
            if (!tri_smooth.is_none()) {
              if (corner_normals.is_none()) {
                throw nb::value_error("Scene.add_mesh: tri_smooth needs corner_normals");
              }
              smooth_values = smooth_flags_from_python(
                  tri_smooth, size_t(triangle_array.shape(0)), "Scene.add_mesh: tri_smooth");
            }
            std::vector<float> corner_uv_values;
            if (!corner_uvs.is_none()) {
              const auto uv_array = cast_array<float>(corner_uvs, "Scene.add_mesh: corner_uvs");
              if (uv_array.ndim() != 3 || uv_array.shape(0) != triangle_array.shape(0) ||
                  uv_array.shape(1) != PAINTERLY_TRIANGLE_CORNERS || uv_array.shape(2) != 2)
              {
                throw nb::type_error("Scene.add_mesh: corner_uvs must have shape (T, 3, 2)");
              }
              corner_uv_values.assign(uv_array.data(), uv_array.data() + uv_array.size());
            }
            std::vector<float> generated_values;
            if (!generated.is_none()) {
              const auto generated_array = cast_array<float>(generated,
                                                             "Scene.add_mesh: generated");
              if (generated_array.ndim() != 2 ||
                  generated_array.shape(0) != vertex_array.shape(0) ||
                  generated_array.shape(1) != PAINTERLY_POINT_FLOATS)
              {
                throw nb::type_error("Scene.add_mesh: generated must have shape (V, 3)");
              }
              generated_values.assign(generated_array.data(),
                                      generated_array.data() + generated_array.size());
            }
            std::vector<float> vertex_values(vertex_array.data(),
                                             vertex_array.data() + vertex_array.size());
            std::vector<uint32_t> triangle_values(triangle_array.data(),
                                                  triangle_array.data() + triangle_array.size());
            std::vector<int> material_values(material_array.data(),
                                             material_array.data() + material_array.size());
            std::vector<PainterlyMeshAttribute> attribute_values;
            if (!attributes.is_none()) {
              nb::sequence entries;
              if (PyUnicode_Check(attributes.ptr()) ||
                  !nb::try_cast<nb::sequence>(attributes, entries)) {
                throw nb::type_error(
                    "Scene.add_mesh: attributes must be a sequence of (name, domain, std, data)");
              }
              for (size_t i = 0; i < nb::len(entries); i++) {
                nb::object entry = entries[i];
                attribute_values.push_back(mesh_attribute_from_python(
                    entry, vertex_array.shape(0), triangle_array.shape(0)));
              }
            }
            return self.add_mesh(vertex_values,
                                 triangle_values,
                                 material_values,
                                 corner_normal_values,
                                 corner_uv_values,
                                 generated_values,
                                 attribute_values,
                                 smooth_values);
          },
          nb::arg("vertices"),
          nb::arg("triangles"),
          nb::arg("tri_material"),
          nb::arg("corner_normals") = nb::none(),
          nb::arg("corner_uvs") = nb::none(),
          nb::arg("generated") = nb::none(),
          nb::arg("attributes") = nb::none(),
          nb::arg("tri_smooth") = nb::none())
      .def(
          "add_ies",
          [](PainterlyScene &self, nb::object text) {
            return self.add_ies(ies_bytes_from_python(text));
          },
          nb::arg("text"))
      .def(
          "ies_is_valid",
          [](const PainterlyScene &self, const int slot) { return self.ies_is_valid(slot); },
          nb::arg("slot"))
      .def(
          "add_image",
          [](PainterlyScene &self,
             nb::object pixels,
             nb::object colorspace,
             nb::object alpha_type,
             nb::object interpolation,
             nb::object extension,
             nb::object converted) {
            const ImagePixelsArray pixel_array = image_pixels_from_python(pixels);
            PainterlyImagePixels image;
            image.colorspace = image_colorspace_from_python(
                image_name_from_python(colorspace, "colorspace"));
            ImageParams params;
            params.alpha_type = image_alpha_from_python(
                image_name_from_python(alpha_type, "alpha_type"));
            params.interpolation = image_interpolation_from_python(
                image_name_from_python(interpolation, "interpolation"));
            params.extension = image_extension_from_python(
                image_name_from_python(extension, "extension"));
            // The converted class takes its floats from `converted` (image.h:57-75); the array is
            // kept alive until the helper has copied it.
            nb::ndarray<nb::numpy, const float, nb::c_contig> converted_array;
            const float *converted_rgba = nullptr;
            if (image.colorspace == PAINTERLY_IMAGE_COLORSPACE_CONVERTED) {
              if (converted.is_none()) {
                throw nb::value_error(
                    "Scene.add_image: colorspace \"converted\" needs converted, the pixels in "
                    "scene linear");
              }
              converted_array = converted_from_python(converted, pixel_array);
              converted_rgba = converted_array.data();
            }
            else if (!converted.is_none()) {
              throw nb::value_error(
                  "Scene.add_image: converted is given only with colorspace \"converted\"");
            }
            if (pixel_array.is_byte) {
              const size_t index = size_t(self.image_count());
              set_image_bytes(image,
                              index,
                              pixel_array.width,
                              pixel_array.height,
                              pixel_array.bytes.data(),
                              converted_rgba);
            }
            else {
              const size_t index = size_t(self.image_count());
              set_image_floats(image,
                               index,
                               pixel_array.width,
                               pixel_array.height,
                               pixel_array.floats.data(),
                               converted_rgba);
            }
            return self.add_image(image, params);
          },
          nb::arg("pixels"),
          nb::arg("colorspace") = "scene_linear",
          nb::arg("alpha_type") = "auto",
          nb::arg("interpolation") = "linear",
          nb::arg("extension") = "clip",
          nb::arg("converted") = nb::none())
      .def(
          "add_object",
          [](PainterlyScene &self,
             const int mesh,
             nb::object object_to_world,
             const int object_id,
             nb::object color,
             nb::object alpha,
             nb::object pass_index,
             nb::object random_id) {
            const std::array<float, 12> transform = object_to_world_from_python(
                object_to_world, "Scene.add_object: object_to_world");
            // Object Info's values (R10): a colour of three reals, an alpha real, a signed
            // pass_index, and an unsigned random_id (Cycles' Random ID, a 32-bit uint).
            const double3 colour = double3_from_python(color, "Scene.add_object: color");
            const double alpha_value = as_real(alpha, "Scene.add_object: alpha");
            const int pass = int_from_python(pass_index, "Scene.add_object: pass_index");
            const long long random = as_integer(random_id, "Scene.add_object: random_id");
            if (random < 0) {
              throw nb::value_error("Scene.add_object: random_id must not be negative");
            }
            if (random > std::numeric_limits<uint32_t>::max()) {
              throw nb::value_error("Scene.add_object: random_id must fit in 32 bits");
            }
            return self.add_object(
                mesh, transform.data(), object_id, colour, alpha_value, pass, uint32_t(random));
          },
          nb::arg("mesh"),
          nb::arg("object_to_world"),
          nb::arg("object_id") = -1,
          nb::arg("color") = nb::make_tuple(0.0, 0.0, 0.0),
          nb::arg("alpha") = 0.0,
          nb::arg("pass_index") = 0,
          nb::arg("random_id") = 0)
      .def(
          "set_object_transform",
          [](PainterlyScene &self, const int object, nb::object object_to_world) {
            const std::array<float, 12> transform = object_to_world_from_python(
                object_to_world, "Scene.set_object_transform: object_to_world");
            self.set_object_transform(object, transform.data());
          },
          nb::arg("object"),
          nb::arg("object_to_world"))
      .def(
          "remove_object",
          [](PainterlyScene &self, const int object) { self.remove_object(object); },
          nb::arg("object"))
      .def(
          "set_colour_rows",
          [](PainterlyScene &self, nb::object xyz_to_rgb, nb::object rec709_to_rgb) {
            const std::vector<float> xyz = colour_matrix_from_python(
                xyz_to_rgb, "Scene.set_colour_rows: xyz_to_rgb");
            const std::vector<float> rec709 = colour_matrix_from_python(
                rec709_to_rgb, "Scene.set_colour_rows: rec709_to_rgb");
            self.set_colour_rows(xyz.data(), rec709.data());
          },
          nb::arg("xyz_to_rgb"),
          nb::arg("rec709_to_rgb"))
      .def(
          "set_camera_smallpaint",
          [](PainterlyScene &self, const int width, const int height, nb::object camera_to_world) {
            // SPEC §7: without a matrix the rays stay in smallpaint space. With one they follow
            // the camera object, and the image must then be square (the smallpaint camera's
            // w scales the row term, so a non-square image is not Blender's).
            if (camera_to_world.is_none()) {
              self.set_camera_smallpaint(width, height);
              return;
            }
            const std::array<double, 12> world = affine_3x4_from_python(
                camera_to_world, "Scene.set_camera_smallpaint: camera_to_world");
            if (width != height) {
              throw nb::value_error(
                  "Scene.set_camera_smallpaint: the image must be square when camera_to_world "
                  "is given");
            }
            self.set_camera_smallpaint(width, height, world.data());
          },
          nb::arg("width"),
          nb::arg("height"),
          nb::arg("camera_to_world") = nb::none())
      .def(
          "set_camera_perspective",
          [](PainterlyScene &self,
             const int width,
             const int height,
             nb::object raster_to_camera,
             nb::object camera_to_world,
             nb::object fit,
             nb::object clip) {
            const std::vector<double> raster = matrix_from_python<double>(
                raster_to_camera, "Scene.set_camera_perspective: raster_to_camera", 4, 4);
            const std::array<double, 12> world = affine_3x4_from_python(
                camera_to_world, "Scene.set_camera_perspective: camera_to_world");
            const std::pair<double, double> range = camera_clip_from_python(
                clip, "Scene.set_camera_perspective");
            self.set_camera_perspective(width,
                                        height,
                                        raster.data(),
                                        world.data(),
                                        camera_fit_from_python(fit),
                                        range.first,
                                        range.second);
          },
          nb::arg("width"),
          nb::arg("height"),
          nb::arg("raster_to_camera"),
          nb::arg("camera_to_world"),
          nb::arg("fit"),
          nb::arg("clip") = nb::make_tuple(0.0, 1.0e30))
      .def(
          "set_camera_orthographic",
          [](PainterlyScene &self,
             const int width,
             const int height,
             nb::object raster_to_camera,
             nb::object camera_to_world,
             nb::object fit,
             nb::object clip) {
            const std::vector<double> raster = matrix_from_python<double>(
                raster_to_camera, "Scene.set_camera_orthographic: raster_to_camera", 4, 4);
            const std::array<double, 12> world = affine_3x4_from_python(
                camera_to_world, "Scene.set_camera_orthographic: camera_to_world");
            const std::pair<double, double> range = camera_clip_from_python(
                clip, "Scene.set_camera_orthographic");
            self.set_camera_orthographic(width,
                                         height,
                                         raster.data(),
                                         world.data(),
                                         camera_fit_from_python(fit),
                                         range.first,
                                         range.second);
          },
          nb::arg("width"),
          nb::arg("height"),
          nb::arg("raster_to_camera"),
          nb::arg("camera_to_world"),
          nb::arg("fit"),
          nb::arg("clip") = nb::make_tuple(0.0, 1.0e30))
      .def(
          "set_background",
          [](PainterlyScene &self, nb::object radiance) {
            self.set_background(double3_from_python(radiance, "set_background"));
          },
          nb::arg("radiance"))
      .def(
          "set_background_shader",
          [](PainterlyScene &self, const int shader) { self.set_background_shader(shader); },
          nb::arg("shader"))
      .def(
          "set_spiral_object",
          [](PainterlyScene &self, nb::object rotation) {
            const std::vector<double> values = matrix_from_python<double>(
                rotation, "Scene.set_spiral_object: rotation", 3, 3);
            self.set_spiral_object(values.data());
          },
          nb::arg("rotation"))
      .def(
          "add_sun",
          [](PainterlyScene &self, nb::object direction, nb::object angle, nb::object radiance) {
            return self.add_sun(double3_from_python(direction, "add_sun: direction"),
                                as_real(angle, "Scene.add_sun: angle"),
                                double3_from_python(radiance, "add_sun: radiance"));
          },
          nb::arg("direction"),
          nb::arg("angle"),
          nb::arg("radiance"))
      .def(
          "set_integrator",
          [](PainterlyScene &self, nb::kwargs knobs) {
            const NodeType *type = PainterlyIntegrator::get_node_type();
            // Every knob of the call is looked up and converted first, and stored only once all of
            // them have converted, so a call that raises leaves get_integrator() unchanged.
            std::vector<StagedKnob> staged;
            staged.reserve(nb::len(knobs));
            for (const auto &item : knobs) {
              const std::string name = nb::cast<std::string>(nb::str(item.first));
              const SocketType *socket = type->find_input(ustring(name));
              if (socket == nullptr) {
                throw nb::value_error(("set_integrator: unknown socket \"" + name + "\"").c_str());
              }
              stage_socket_from_python(staged, *socket, item.second);
            }
            for (const StagedKnob &knob : staged) {
              apply_staged_knob(self.integrator, knob);
            }
          },
          nb::arg("knobs"))
      .def("get_integrator", [](const PainterlyScene &self) {
        const NodeType *type = PainterlyIntegrator::get_node_type();
        nb::dict values;
        for (const SocketType &socket : type->inputs) {
          values[socket.name.string().c_str()] = get_socket(self.integrator, socket);
        }
        return values;
      });

  nb::class_<PainterlySession>(m, "Session")
      .def(nb::init<PainterlyScene &, int>(),
           nb::arg("scene"),
           nb::arg("threads") = 0,
           // The session holds a reference to its scene until start() takes the snapshot, so the
           // Python Scene must outlive the Session (T3.15).
           nb::keep_alive<1, 2>())
      .def(
          "start",
          [](PainterlySession &self,
             const int passes,
             const int batch,
             const std::vector<std::string> &data_passes) {
            uint32_t flags = 0;
            for (const std::string &name : data_passes) {
              flags |= data_pass_by_name(name).flag;
            }
            self.start(passes, batch, flags);
          },
          nb::arg("passes"),
          nb::arg("batch") = 1,
          nb::arg("data_passes") = std::vector<std::string>(),
          // The snapshot of start() and the start-up of the render thread happen while this call
          // runs, and nothing in it needs the GIL, so it is released (T3.15).
          nb::call_guard<nb::gil_scoped_release>())
      .def(
          "wait",
          [](PainterlySession &self, const std::optional<double> timeout) {
            // session.h: a negative timeout waits forever, which is the pyi's None.
            return self.wait(timeout.has_value() ? *timeout : -1.0);
          },
          nb::arg("timeout") = nb::none(),
          // Blocking with the GIL held would freeze every Python thread for the whole render, so
          // the GIL is released for the wait (T3.15).
          nb::call_guard<nb::gil_scoped_release>())
      .def("cancel", [](PainterlySession &self) { self.cancel(); })
      .def("progress",
           [](const PainterlySession &self) {
             const PainterlySessionProgress progress = self.progress();
             nb::dict report;
             report["state"] = session_state_name(progress.state);
             report["passes_done"] = progress.passes_done;
             report["passes_total"] = progress.passes_total;
             report["elapsed"] = progress.elapsed;
             report["error"] = progress.error;
             return report;
           })
      .def("combined",
           [](const PainterlySession &self) {
             const PainterlyRenderBuffers buffers = self.buffers_copy();
             return numpy_copy<double>(
                 buffers.combined,
                 {size_t(buffers.height), size_t(buffers.width), size_t(PAINTERLY_CHANNELS)});
           })
      .def("k_consumed",
           [](const PainterlySession &self) {
             const PainterlyRenderBuffers buffers = self.buffers_copy();
             return numpy_copy<uint64_t>(buffers.k_consumed,
                                         {size_t(buffers.height), size_t(buffers.width)});
           })
      .def("object_id",
           [](const PainterlySession &self) {
             const PainterlyRenderBuffers buffers = self.buffers_copy();
             return numpy_copy<int32_t>(buffers.object_id,
                                        {size_t(buffers.height), size_t(buffers.width)});
           })
      .def(
          "data_pass",
          [](const PainterlySession &self, const std::string &name) {
            const DataPassName &entry = data_pass_by_name(name);
            return data_pass_array(self.buffers_copy(), entry);
          },
          nb::arg("name"));
}

}  // namespace

CCL_NAMESPACE_END

NB_MODULE(_painterly, m)
{
  painterly::bind_module(m);
}
