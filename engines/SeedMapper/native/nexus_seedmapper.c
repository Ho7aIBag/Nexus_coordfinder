#include <stdint.h>
#include <stdlib.h>
#include "generator.h"
#include "finders.h"
#include "biomes.h"
#include "util.h"

#if defined(_WIN32)
#define NSM_EXPORT __declspec(dllexport)
#else
#define NSM_EXPORT __attribute__((visibility("default")))
#endif

typedef struct {
    Generator generator;
    uint64_t seed;
    int dimension;
} NsmContext;

NSM_EXPORT int nsm_abi_version(void) { return 1; }
NSM_EXPORT const char *nsm_version(void) { return "SeedMapper cubiomes fork / Minecraft 26.4"; }

NSM_EXPORT void *nsm_create(uint64_t seed, int dimension)
{
    NsmContext *ctx = (NsmContext *)calloc(1, sizeof(NsmContext));
    if (!ctx) return NULL;
    ctx->seed = seed;
    ctx->dimension = dimension;
    setupGenerator(&ctx->generator, MC_26_4, 0);
    applySeed(&ctx->generator, dimension, seed);
    return ctx;
}

NSM_EXPORT void nsm_destroy(void *opaque)
{
    if (opaque) free(opaque);
}

NSM_EXPORT int nsm_biome_at(void *opaque, int x, int y, int z)
{
    NsmContext *ctx = (NsmContext *)opaque;
    if (!ctx) return -1;
    return getBiomeAt(&ctx->generator, 1, x, y, z);
}

NSM_EXPORT const char *nsm_biome_name(int biome_id)
{
    return biome2str(MC_26_4, biome_id);
}

NSM_EXPORT int nsm_structure_pos(uint64_t seed, int structure_type,
                                  int region_x, int region_z,
                                  int *out_x, int *out_z)
{
    Pos p;
    if (!out_x || !out_z) return 0;
    if (!getStructurePos(structure_type, MC_26_4, seed, region_x, region_z, &p))
        return 0;
    *out_x = p.x;
    *out_z = p.z;
    return 1;
}

NSM_EXPORT int nsm_structure_viable(void *opaque, int structure_type, int x, int z)
{
    NsmContext *ctx = (NsmContext *)opaque;
    if (!ctx) return 0;
    return isViableStructurePos(structure_type, &ctx->generator, x, z, 0);
}

