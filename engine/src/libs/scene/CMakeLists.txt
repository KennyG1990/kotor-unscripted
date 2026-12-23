# Copyright (c) 2020-2023 The reone project contributors

# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

set(SCENE_INCLUDE_DIR ${REONE_INCLUDE_DIR}/reone/scene)
set(SCENE_SOURCE_DIR ${CMAKE_SOURCE_DIR}/src/libs/scene)

set(SCENE_HEADERS
    ${SCENE_INCLUDE_DIR}/animeventlistener.h
    ${SCENE_INCLUDE_DIR}/animproperties.h
    ${SCENE_INCLUDE_DIR}/bodymarks.h
    ${SCENE_INCLUDE_DIR}/collision.h
    ${SCENE_INCLUDE_DIR}/di/module.h
    ${SCENE_INCLUDE_DIR}/di/services.h
    ${SCENE_INCLUDE_DIR}/drawdebug.h
    ${SCENE_INCLUDE_DIR}/fogproperties.h
    ${SCENE_INCLUDE_DIR}/footplant.h
    ${SCENE_INCLUDE_DIR}/graph.h
    ${SCENE_INCLUDE_DIR}/graphs.h
    ${SCENE_INCLUDE_DIR}/interp.h
    ${SCENE_INCLUDE_DIR}/lightfittings.h
    ${SCENE_INCLUDE_DIR}/lightprobes.h
    ${SCENE_INCLUDE_DIR}/objectlights.h
    ${SCENE_INCLUDE_DIR}/grassproperties.h
    ${SCENE_INCLUDE_DIR}/hiltstow.h
    ${SCENE_INCLUDE_DIR}/childlist.h
    ${SCENE_INCLUDE_DIR}/node.h
    ${SCENE_INCLUDE_DIR}/node/camera.h
    ${SCENE_INCLUDE_DIR}/node/dummy.h
    ${SCENE_INCLUDE_DIR}/node/emitter.h
    ${SCENE_INCLUDE_DIR}/node/grass.h
    ${SCENE_INCLUDE_DIR}/node/grasscluster.h
    ${SCENE_INCLUDE_DIR}/node/light.h
    ${SCENE_INCLUDE_DIR}/node/mesh.h
    ${SCENE_INCLUDE_DIR}/node/model.h
    ${SCENE_INCLUDE_DIR}/node/modelnode.h
    ${SCENE_INCLUDE_DIR}/node/particle.h
    ${SCENE_INCLUDE_DIR}/node/sound.h
    ${SCENE_INCLUDE_DIR}/node/trigger.h
    ${SCENE_INCLUDE_DIR}/node/walkmesh.h
    ${SCENE_INCLUDE_DIR}/particleutil.h
    ${SCENE_INCLUDE_DIR}/proceduralbody.h
    ${SCENE_INCLUDE_DIR}/roomocclusion.h
    ${SCENE_INCLUDE_DIR}/sabermarks.h
    ${SCENE_INCLUDE_DIR}/render/pass.h
    ${SCENE_INCLUDE_DIR}/render/pass/retro.h
    ${SCENE_INCLUDE_DIR}/render/pass/pbr.h
    ${SCENE_INCLUDE_DIR}/render/pipeline.h
    ${SCENE_INCLUDE_DIR}/render/pipeline/retro.h
    ${SCENE_INCLUDE_DIR}/render/pipeline/pbr.h
    ${SCENE_INCLUDE_DIR}/render/pipeline/vkrt.h
    ${SCENE_INCLUDE_DIR}/render/vkrt.h
    ${SCENE_INCLUDE_DIR}/types.h
    ${SCENE_INCLUDE_DIR}/user.h
    ${SCENE_INCLUDE_DIR}/weather.h
    ${SCENE_INCLUDE_DIR}/weatheraudio.h)

set(SCENE_SOURCES
    ${SCENE_SOURCE_DIR}/bodymarks.cpp
    ${SCENE_SOURCE_DIR}/di/module.cpp
    ${SCENE_SOURCE_DIR}/drawdebug.cpp
    ${SCENE_SOURCE_DIR}/footplant.cpp
    ${SCENE_SOURCE_DIR}/graph.cpp
    ${SCENE_SOURCE_DIR}/graphs.cpp
    ${SCENE_SOURCE_DIR}/hiltstow.cpp
    ${SCENE_SOURCE_DIR}/interp.cpp
    ${SCENE_SOURCE_DIR}/lightfittings.cpp
    ${SCENE_SOURCE_DIR}/lightprobes.cpp
    ${SCENE_SOURCE_DIR}/objectlights.cpp
    ${SCENE_SOURCE_DIR}/node.cpp
    ${SCENE_SOURCE_DIR}/node/camera.cpp
    ${SCENE_SOURCE_DIR}/node/emitter.cpp
    ${SCENE_SOURCE_DIR}/node/grass.cpp
    ${SCENE_SOURCE_DIR}/node/light.cpp
    ${SCENE_SOURCE_DIR}/node/mesh.cpp
    ${SCENE_SOURCE_DIR}/node/model.cpp
    ${SCENE_SOURCE_DIR}/node/modelnode.cpp
    ${SCENE_SOURCE_DIR}/node/particle.cpp
    ${SCENE_SOURCE_DIR}/node/sound.cpp
    ${SCENE_SOURCE_DIR}/node/trigger.cpp
    ${SCENE_SOURCE_DIR}/node/walkmesh.cpp
    ${SCENE_SOURCE_DIR}/particleutil.cpp
    ${SCENE_SOURCE_DIR}/proceduralbody.cpp
    ${SCENE_SOURCE_DIR}/roomocclusion.cpp
    ${SCENE_SOURCE_DIR}/sabermarks.cpp
    ${SCENE_SOURCE_DIR}/render/pass/retro.cpp
    ${SCENE_SOURCE_DIR}/render/pass/pbr.cpp
    ${SCENE_SOURCE_DIR}/render/pipeline.cpp
    ${SCENE_SOURCE_DIR}/render/pipeline/retro.cpp
    ${SCENE_SOURCE_DIR}/render/pipeline/pbr.cpp
    ${SCENE_SOURCE_DIR}/render/pipeline/vkrt.cpp
    ${SCENE_SOURCE_DIR}/render/vkrt.cpp
    ${SCENE_SOURCE_DIR}/weatheraudio.cpp)

add_library(scene STATIC ${SCENE_HEADERS} ${SCENE_SOURCES} ${CLANG_FORMAT_PATH})
set_target_properties(scene PROPERTIES ARCHIVE_OUTPUT_DIRECTORY ${CMAKE_BINARY_DIR}$<$<CONFIG:Debug>:/debug>/lib)
set_target_properties(scene PROPERTIES DEBUG_POSTFIX "d")
target_precompile_headers(scene PRIVATE ${CMAKE_SOURCE_DIR}/src/pch.h)

if(REONE_HAVE_VULKAN_RT)
    set(VKRT_GEN_DIR ${CMAKE_BINARY_DIR}/generated)
    set(VKRT_TRACE_SPV ${VKRT_GEN_DIR}/vkrt_trace.spv)
    set(VKRT_TEMPORAL_SPV ${VKRT_GEN_DIR}/vkrt_temporal.spv)
    set(VKRT_ATROUS_SPV ${VKRT_GEN_DIR}/vkrt_atrous.spv)
    set(VKRT_SPV_HEADER ${VKRT_GEN_DIR}/vkrt_shaders_spv.h)

    add_custom_command(
        OUTPUT ${VKRT_TRACE_SPV}
        COMMAND ${CMAKE_COMMAND} -E make_directory ${VKRT_GEN_DIR}
        COMMAND ${GLSLANG_VALIDATOR} --target-env vulkan1.2 -V ${CMAKE_SOURCE_DIR}/glsl/vkrt_trace.comp -o ${VKRT_TRACE_SPV}
        DEPENDS ${CMAKE_SOURCE_DIR}/glsl/vkrt_trace.comp
        COMMENT "Compiling vkrt_trace.comp -> SPIR-V")
    add_custom_command(
        OUTPUT ${VKRT_TEMPORAL_SPV}
        COMMAND ${CMAKE_COMMAND} -E make_directory ${VKRT_GEN_DIR}
        COMMAND ${GLSLANG_VALIDATOR} --target-env vulkan1.2 -V ${CMAKE_SOURCE_DIR}/glsl/vkrt_temporal.comp -o ${VKRT_TEMPORAL_SPV}
        DEPENDS ${CMAKE_SOURCE_DIR}/glsl/vkrt_temporal.comp
        COMMENT "Compiling vkrt_temporal.comp -> SPIR-V")
    add_custom_command(
        OUTPUT ${VKRT_ATROUS_SPV}
        COMMAND ${CMAKE_COMMAND} -E make_directory ${VKRT_GEN_DIR}
        COMMAND ${GLSLANG_VALIDATOR} --target-env vulkan1.2 -V ${CMAKE_SOURCE_DIR}/glsl/vkrt_atrous.comp -o ${VKRT_ATROUS_SPV}
        DEPENDS ${CMAKE_SOURCE_DIR}/glsl/vkrt_atrous.comp
        COMMENT "Compiling vkrt_atrous.comp -> SPIR-V")
    add_custom_command(
        OUTPUT ${VKRT_SPV_HEADER}
        COMMAND ${Python3_EXECUTABLE} ${CMAKE_SOURCE_DIR}/tools/dev/embed_spv.py
            --out ${VKRT_SPV_HEADER}
            kVkrtTraceSpv=${VKRT_TRACE_SPV}
            kVkrtTemporalSpv=${VKRT_TEMPORAL_SPV}
            kVkrtAtrousSpv=${VKRT_ATROUS_SPV}
        DEPENDS ${VKRT_TRACE_SPV} ${VKRT_TEMPORAL_SPV} ${VKRT_ATROUS_SPV} ${CMAKE_SOURCE_DIR}/tools/dev/embed_spv.py
        COMMENT "Embedding Vulkan RT SPIR-V shaders")

    add_custom_target(generate_vkrt_shaders DEPENDS ${VKRT_SPV_HEADER})
    add_dependencies(scene generate_vkrt_shaders)
    target_compile_definitions(scene PRIVATE REONE_HAVE_VULKAN_RT=1)
    target_include_directories(scene PRIVATE ${VULKAN_RT_INCLUDE_DIR} ${VKRT_GEN_DIR})
endif()
