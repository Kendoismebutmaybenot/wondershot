# The Graphics tab's Fog (host/wonder_scene.c). Off, the game takes the way it has itself for a view without fog.
SITES = (
    (0x800D52E8, 0x79400509, "hos_wonder_fog_count(c);"),  # a view's environment block: the number of fogs
    (0x800D5358, 0x79400509, "hos_wonder_fog_count(c);"),  # the same of the area the camera is leaving
)
