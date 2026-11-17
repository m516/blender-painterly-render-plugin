/* Shim: replaces Cycles util/log.h without OIIO (upstream includes util/string.h) */
/* SPDX-FileCopyrightText: 2011-2022 Blender Foundation
 *
 * SPDX-License-Identifier: Apache-2.0 */

/* Modified by the Painterly project: LOG_ERROR, LOG_WARNING, LOG_INFO, LOG_DEBUG and LOG_TRACE
 * stream to std::cerr, each prefixed with its level, instead of through upstream's LogMessage.
 * LogLevel (util/log.h:17-29), LOG_IS_ON (util/log.h:113) and the float3 stream operator
 * (util/log.cpp:137-141) are upstream's; LOG_LEVEL is upstream's variable (util/log.h:76,
 * util/log.cpp:17) as an inline variable. LOG_DEBUG and LOG_TRACE write only when LOG_IS_ON of
 * their level, as upstream's LOG(LOG_LEVEL_DEBUG) and LOG(LOG_LEVEL_TRACE) do (util/log.h:83-108).
 * Upstream's log configuration is not needed until a card vendors code that calls it. */

#pragma once

#define PAINTERLY_SHIM_UTIL_LOG_H 1

#include <iostream>

#include "util/types.h"

#define LOG_ERROR (painterly_count_log_error(), std::cerr << "Error: ")
#define LOG_WARNING (std::cerr << "Warning: ")
#define LOG_INFO (std::cerr << "Info: ")

/* Upstream's LOG_DFATAL (util/log.h:100). Cycles' release build, compiled with NDEBUG, drops the
 * message (util/log.h:83-87); a debug build logs it and aborts (util/log.cpp:126-128). The shim
 * keeps the release behaviour: the streamed expressions compile and never run. The vendored
 * RaycastNode helpers get_socket_type and get_node_attribute_output_type
 * (scene/shader_nodes.cpp:8186, :8201) use it for an attribute output type outside their enum
 * (V1X-NODES batch 31). */
#define LOG_DFATAL \
  if (true) { \
  } \
  else \
    (std::cerr << "Fatal: ")

CCL_NAMESPACE_BEGIN

/* TQ.4 F2, F14: an error that the shader compiler logs is otherwise invisible.
 * SVMCompiler::stack_find_offset only logs LOG_ERROR when the SVM stack is full, and compile_type
 * then clears the program, so PainterlyShaderManager counts the errors of each compile and refuses
 * a shader that logged one (shader_manager.h, device_update_shader). The count is per thread, so
 * an error on another thread cannot refuse this thread's shader. */
inline int &painterly_log_error_count()
{
  static thread_local int count = 0;
  return count;
}

inline void painterly_count_log_error()
{
  painterly_log_error_count()++;
}

/* Log Levels */

enum LogLevel {
  LOG_LEVEL_FATAL = 0,          /* Fatal error, application will abort */
  LOG_LEVEL_DFATAL = 1,         /* Fatal error in debug build only */
  LOG_LEVEL_ERROR = 2,          /* Error */
  LOG_LEVEL_DERROR = 3,         /* Error in debug build only */
  LOG_LEVEL_WARNING = 4,        /* Warning */
  LOG_LEVEL_DWARNING = 5,       /* Warning in debug build only */
  LOG_LEVEL_INFO_IMPORTANT = 6, /* Important info that is printed by default */
  LOG_LEVEL_INFO = 7,           /* Info about devices, scene contents and features used. */
  LOG_LEVEL_DEBUG = 8,          /* Work being performed and timing/memory stats about that work. */
  LOG_LEVEL_TRACE = 9,          /* Verbose debug messages, to trace code being executed. */
  LOG_LEVEL_UNKNOWN = -1,
};

/* The current level, LOG_LEVEL_INFO_IMPORTANT by default (util/log.cpp:17). */
inline LogLevel LOG_LEVEL = LOG_LEVEL_INFO_IMPORTANT;

/* Check if logging is enabled, to avoid doing expensive work to compute
 * the logging message. Note that any work to the right of LOG(level) will
 * not be evaulated if logging for that level is disabled. */
#define LOG_IS_ON(level) ((level) <= LOG_LEVEL)

/* The streamed expressions compile at every level, and run only when the level is on. */
#define LOG_TRACE \
  if (!LOG_IS_ON(LOG_LEVEL_TRACE)) { \
  } \
  else \
    (std::cerr << "Trace: ")

/* LOG_DEBUG writes only when LOG_IS_ON(LOG_LEVEL_DEBUG), as upstream's LOG(LOG_LEVEL_DEBUG) does
 * (util/log.h:107). scene/svm.cpp:1022 and PainterlyShaderManager (card T6.5) use it. */
#define LOG_DEBUG \
  if (!LOG_IS_ON(LOG_LEVEL_DEBUG)) { \
  } \
  else \
    (std::cerr << "Debug: ")

inline std::ostream &operator<<(std::ostream &os, const float3 &value)
{
  os << "(" << value.x << ", " << value.y << ", " << value.z << ")";
  return os;
}

CCL_NAMESPACE_END
